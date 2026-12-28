"""自主活跃度（LLM 感知群况 → 自主调节）单元测试。

覆盖：零影响基线、单步平滑、区间钳制、时间衰减、pin/off、LLM 响应解析，
以及决策模型侧（概率/阈值/冷却）是否真的吃到偏置。
"""
import json
import os
import shutil
import time
from pathlib import Path

import pytest

from joha.decision.activity import BASELINE, ActivityController
from joha.decision.reply_decision import MessageContext, _get_threshold, compute_reply_prob

GROUP = "123456"
# 与 test_persona_instance 一致：用仓库内临时目录（系统临时区在沙箱里不可写）
_TMP = Path(__file__).resolve().parent / ".tmp_activity"


@pytest.fixture()
def controller():
    shutil.rmtree(_TMP, ignore_errors=True)
    _TMP.mkdir(parents=True, exist_ok=True)
    yield ActivityController(path=str(_TMP / "activity.json"))
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture()
def patched(monkeypatch, controller):
    """把决策模型读的全局控制器换成测试实例"""
    import joha.decision.reply_decision as rd

    monkeypatch.setattr(rd, "activity_controller", controller)
    return controller


def _ctx(**kwargs) -> MessageContext:
    base = {"text": "今天这事你们怎么看", "user_id": "10001", "group_id": GROUP}
    base.update(kwargs)
    return MessageContext(**base)


# ── 零影响基线 ──────────────────────────────────────────────────────


def test_fresh_state_is_neutral(controller):
    bias = controller.bias(GROUP)
    assert bias.is_neutral
    assert controller.snapshot(GROUP) == (BASELINE, BASELINE)


def test_neutral_state_does_not_change_probability(patched):
    neutral_ctx = _ctx()
    prob_neutral = compute_reply_prob(neutral_ctx)
    assert "self_activity" not in " ".join(neutral_ctx.reasons)

    patched.pin(GROUP, BASELINE)
    assert abs(compute_reply_prob(_ctx()) - prob_neutral) < 1e-9


# ── 平滑与边界 ──────────────────────────────────────────────────────


def test_apply_is_step_limited(controller):
    controller.apply_evaluation(GROUP, energy=1.0, talkativeness=0.0, mood="兴奋")
    energy, talkativeness = controller.snapshot(GROUP)
    # 真实时间衰减会在两次调用之间产生极小偏差，容差放宽到 1e-3 仍足以验证单步上限
    assert energy == pytest.approx(BASELINE + 0.15, abs=1e-3)
    assert talkativeness == pytest.approx(BASELINE - 0.15, abs=1e-3)


def test_values_are_clamped(controller):
    for _ in range(20):
        controller.apply_evaluation(GROUP, energy=1.0, talkativeness=1.0)
    energy, talkativeness = controller.snapshot(GROUP)
    assert energy <= 0.95 + 1e-9
    assert talkativeness <= 0.95 + 1e-9

    for _ in range(40):
        controller.apply_evaluation(GROUP, energy=0.0, talkativeness=0.0)
    energy, talkativeness = controller.snapshot(GROUP)
    assert energy >= 0.15 - 1e-9
    assert talkativeness >= 0.15 - 1e-9


def test_decays_back_to_baseline(controller):
    controller.apply_evaluation(GROUP, energy=1.0, talkativeness=1.0)
    energy_now, _ = controller.snapshot(GROUP)
    assert energy_now > BASELINE

    # 假装状态是 2 小时前的：应显著回归基线
    item = controller._get(GROUP)
    item.updated_at = time.time() - 7200
    energy_old, _ = controller.snapshot(GROUP)
    assert BASELINE < energy_old < energy_now


# ── 人工干预 ────────────────────────────────────────────────────────


def test_pin_raises_activity(patched):
    patched.pin(GROUP, 0.95)
    bias = patched.bias(GROUP)
    assert bias.logit_bonus > 0.5
    assert bias.threshold_delta < -0.1
    assert bias.cooldown_scale < 1.0


def test_off_and_auto_modes(controller):
    controller.pin(GROUP, 0.95)
    controller.set_mode(GROUP, "off")
    assert controller.bias(GROUP).is_neutral
    assert controller.snapshot(GROUP) == (BASELINE, BASELINE)

    controller.set_mode(GROUP, "auto")
    assert controller.due(GROUP) is False  # 刚切换：无累计消息，不该触发


def test_reset_restores_baseline(controller):
    controller.pin(GROUP, 0.95)
    controller.note_message(GROUP)
    controller.reset(GROUP)
    item = controller._get(GROUP)
    assert (item.energy, item.talkativeness) == (BASELINE, BASELINE)
    assert item.mode == "auto"
    assert item.msg_count == 0


def test_due_requires_both_message_count_and_interval(controller):
    assert controller.due(GROUP) is False
    for _ in range(15):
        controller.note_message(GROUP)
    assert controller.due(GROUP) is True

    controller.apply_evaluation(GROUP, energy=0.6, talkativeness=0.6)
    assert controller.due(GROUP) is False  # 刚评估过，间隔未到
    for _ in range(15):
        controller.note_message(GROUP)
    assert controller.due(GROUP) is False


# ── 响应解析 ────────────────────────────────────────────────────────


def test_parse_response_variants(controller):
    assert controller.parse_response('{"energy": 0.8, "talkativeness": 0.6}')["energy"] == 0.8

    fenced = '```json\n{"energy": 0.3, "talkativeness": 0.4, "mood": "平静", "reason": "没人接话"}\n```'
    parsed = controller.parse_response(fenced)
    assert parsed["mood"] == "平静"

    noisy = '好的，结果如下：{"energy": 2, "talkativeness": -1} 以上'
    parsed = controller.parse_response(noisy)
    assert parsed["energy"] == 1.0 and parsed["talkativeness"] == 0.0

    assert controller.parse_response("完全不是 JSON") is None
    assert controller.parse_response('{"energy": 0.5}') is None


def test_apply_persists_to_disk(controller):
    controller.apply_evaluation(GROUP, energy=0.9, talkativeness=0.2, mood="冷淡", reason="在吵架")
    raw = json.loads((_TMP / "activity.json").read_text(encoding="utf-8"))
    assert raw[GROUP]["mood"] == "冷淡"
    assert raw[GROUP]["eval_count"] == 1


# ── 决策模型接线 ────────────────────────────────────────────────────


def test_high_activity_raises_probability_and_lowers_threshold(patched):
    baseline_ctx = _ctx()
    prob_neutral = compute_reply_prob(baseline_ctx)
    threshold_neutral = _get_threshold(baseline_ctx)

    patched.pin(GROUP, 0.95)
    hot_ctx = _ctx()
    prob_hot = compute_reply_prob(hot_ctx)
    threshold_hot = _get_threshold(hot_ctx)

    assert prob_hot > prob_neutral
    assert threshold_hot < threshold_neutral
    assert any(reason.startswith("self_activity") for reason in hot_ctx.reasons)


def test_low_activity_suppresses(patched):
    neutral_ctx = _ctx()
    prob_neutral = compute_reply_prob(neutral_ctx)
    threshold_neutral = _get_threshold(neutral_ctx)

    patched.pin(GROUP, 0.15)
    low_ctx = _ctx()
    assert compute_reply_prob(low_ctx) < prob_neutral
    assert _get_threshold(low_ctx) > threshold_neutral


def test_private_chat_ignores_activity(patched):
    patched.pin(GROUP, 0.95)
    private_ctx = _ctx(is_private=True)
    neutral_ctx = _ctx(is_private=True)
    patched.set_mode(GROUP, "off")
    assert compute_reply_prob(private_ctx) == pytest.approx(compute_reply_prob(neutral_ctx))


def test_passive_group_mode_ignores_activity(patched):
    patched.pin(GROUP, 0.95)
    passive = _ctx(group_mode="passive")
    active = _ctx(group_mode="active")
    assert compute_reply_prob(active) > compute_reply_prob(passive)


def test_disabled_config_is_neutral(monkeypatch, controller):
    import joha.decision.reply_config as rc

    monkeypatch.setattr(rc, "_CACHE_DATA", {"activity": {"enabled": False}})
    monkeypatch.setattr(rc, "_CACHE_MTIME", os.path.getmtime(rc.REPLY_DECISION_FILE))

    controller.pin(GROUP, 0.95)
    assert controller.bias(GROUP).is_neutral
