"""智能分句器测试：规则断句、约束保持、配置开关与打字延迟。"""
import asyncio

from joha.messaging import splitter as splitter_mod
from joha.messaging.splitter import SentenceSplitter, rule_split, _signature


def _cfg(**kwargs):
    base = dict(splitter_mod._DEFAULTS)
    base.update(kwargs)
    return base


def test_rule_split_keeps_every_character():
    text = "今天天气不错啊。你们吃饭了吗？我刚写完作业～感觉还行，就是有点累！"
    segments = rule_split(text, 4, 60)
    assert len(segments) > 1
    assert _signature("".join(segments)) == _signature(text)


def test_rule_split_does_not_break_inside_url_or_code():
    text = "看这个 https://example.com/a/b?x=1 很有用。还有 `print(1)` 这段代码。"
    segments = rule_split(text, 4, 60)
    assert any("https://example.com/a/b?x=1" in seg for seg in segments)
    assert any("`print(1)`" in seg for seg in segments)
    assert _signature("".join(segments)) == _signature(text)


def test_short_reply_is_not_split(monkeypatch):
    monkeypatch.setattr(splitter_mod, "_load_cfg", lambda: _cfg(mode="rule"))
    assert asyncio.run(SentenceSplitter().split("好")) == ["好"]


def test_disabled_returns_whole_text(monkeypatch):
    monkeypatch.setattr(splitter_mod, "_load_cfg", lambda: _cfg(enabled=False))
    text = "第一条。第二条。第三条。"
    assert asyncio.run(SentenceSplitter().split(text)) == [text]


def test_respects_max_segments(monkeypatch):
    monkeypatch.setattr(
        splitter_mod, "_load_cfg", lambda: _cfg(mode="rule", max_segments=2),
    )
    text = "一。二。三。四。五。六。"
    assert len(asyncio.run(SentenceSplitter().split(text))) <= 2


def test_empty_text_returns_empty_list(monkeypatch):
    monkeypatch.setattr(splitter_mod, "_load_cfg", lambda: _cfg())
    assert asyncio.run(SentenceSplitter().split("   ")) == []


def test_delay_is_clamped_per_char(monkeypatch):
    monkeypatch.setattr(
        splitter_mod, "_load_cfg",
        lambda: _cfg(delay_min=0.5, delay_max=0.5, delay_per_char=0.1, delay_cap=1.0),
    )
    splitter = SentenceSplitter()
    assert splitter.delay_for("") == 0.5
    assert splitter.delay_for("一二三四五") == 1.0  # 0.5 + 5*0.1 = 1.0，等于上限
    assert splitter.delay_for("一" * 100) == 1.0  # 超出上限被裁剪
