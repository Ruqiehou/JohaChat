"""群友档案标准 JSON（user_dossier）与 Schema 测试。"""
from __future__ import annotations

import asyncio
import json

import pytest

from joha.managers import user_dossier as dossier_mod
from joha.managers import user_profile as up_mod
from joha.managers.user_profile import UserProfileManager
from joha.schemas.loader import load_schema


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "PROFILES_FILE", str(tmp_path / "user_profiles.json"))
    monkeypatch.setattr(up_mod, "PROFILES_DIR", str(tmp_path))
    return UserProfileManager()


@pytest.fixture
def memory(tmp_path, monkeypatch):
    from joha.memory import long_term as lt_mod

    mem = lt_mod.LongTermMemory(path=str(tmp_path / "long_term.json"))
    monkeypatch.setattr(lt_mod, "long_term_memory", mem)
    return mem


@pytest.fixture
def fake_style(monkeypatch):
    import importlib

    sl_mod = importlib.import_module("joha.managers.style_learner")

    class FakeStyleLearner:
        def __init__(self):
            self.styles = {
                "10001": {
                    "message_count": 120,
                    "avg_length": 18.5,
                    "emoji_usage": 0.2,
                    "common_particles": ["啊", "吧"],
                    "common_slang": ["666"],
                    "sentence_types": {"statement": 90, "question": 20, "exclamation": 10},
                    "punctuation_avg": {
                        "ellipsis": 0.05, "comma": 2.1, "period": 0.2,
                        "exclamation": 0.4, "question": 0.3, "tilde": 0.35,
                    },
                    "english_ratio": 0.06,
                    "network_slang_usage": 0.25,
                    "formality_score": 0.1,
                    "humor_score": 0.6,
                    "sentiment_score": 0.7,
                    "active_hours": {"22": 30, "20": 12, "18": 5},
                    "vocabulary": ["开黑", "吃饭"],
                }
            }

        def get_user_style_prompt(self, userid):
            return ""

    fake = FakeStyleLearner()
    monkeypatch.setattr(sl_mod, "style_learner", fake)
    return fake


def _prepare(manager, memory):
    manager.observe("10001", nickname="小明", group_id="g1")
    manager.record_message("10001", "今晚开黑吗？", group_id="g1", is_question=True)
    memory.remember("我叫小明", scope="user", scope_id="10001")
    memory.remember("我喜欢吃辣的", scope="user", scope_id="10001", kind="preference")


def test_all_schemas_are_valid_json_schema():
    from jsonschema import Draft202012Validator

    for name in (
        dossier_mod.DOSSIER_SCHEMA,
        dossier_mod.PROFILE_SCHEMA,
        dossier_mod.LONG_TERM_ITEM_SCHEMA,
        dossier_mod.LONG_TERM_STORE_SCHEMA,
    ):
        Draft202012Validator.check_schema(load_schema(name))


def test_build_dossier_matches_standard_schema(manager, memory, fake_style, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    _prepare(manager, memory)

    dossier = dossier_mod.build_dossier("10001")
    assert dossier_mod.validate_dossier(dossier) == []
    assert dossier["schema_version"] == dossier_mod.DOSSIER_SCHEMA_VERSION
    assert dossier["user_id"] == "10001"
    assert dossier["label"] == "用户小明(10001)"
    assert dossier["identity"]["nickname"] == "小明"
    assert dossier["identity"]["groups"] == ["g1"]
    assert dossier["stats"]["total_messages"] == 1
    assert dossier["stats"]["question_ratio"] == 1.0
    assert dossier["tags"]["preferred_style"] == ""
    assert dossier["style"]["message_count"] == 120
    assert dossier["style"]["active_hours"] == ["22", "20", "18"]
    assert dossier["style"]["sentence_types"]["question"] == 20
    assert dossier["style"]["punctuation_avg"]["tilde"] == 0.35
    assert dossier["style"]["english_ratio"] == 0.06
    assert dossier["style"]["network_slang_usage"] == 0.25
    assert {m["content"] for m in dossier["memories"]} == {"我喜欢吃辣的", "我叫小明"}
    assert dossier["flags"] == {"is_blocked": False, "is_vip": False}

    # 落盘画像本身也符合 user_profile schema
    assert dossier_mod.validate_profile(manager.peek("10001").to_dict()) == []

    text = dossier_mod.dossier_to_json("10001")
    assert json.loads(text)["user_id"] == "10001"


def test_build_dossier_unknown_user_is_valid(manager, memory, monkeypatch):
    import importlib

    sl_mod = importlib.import_module("joha.managers.style_learner")
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    monkeypatch.setattr(sl_mod, "style_learner", type("S", (), {"styles": {}})())

    dossier = dossier_mod.build_dossier("99999")
    assert dossier_mod.validate_dossier(dossier) == []
    assert dossier["stats"]["activity_level"] == "inactive"
    assert dossier["style"] is None
    assert dossier["memories"] == []


def test_validate_dossier_reports_bad_data(manager, memory, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    dossier = dossier_mod.build_dossier("10001")
    dossier["stats"]["total_messages"] = -1
    del dossier["flags"]

    errors = dossier_mod.validate_dossier(dossier)
    assert errors
    assert any("total_messages" in e for e in errors)


def test_profile_store_envelope_and_legacy_compat(tmp_path, manager, monkeypatch):
    manager.observe("10001", nickname="小明", group_id="g1")
    manager.save_all()

    raw = json.loads((tmp_path / "user_profiles.json").read_text(encoding="utf-8"))
    assert raw["schema_version"] == up_mod.PROFILE_STORE_VERSION
    assert "updated_at" in raw
    assert raw["profiles"]["10001"]["nickname"] == "小明"

    # 旧版平铺格式仍可加载
    legacy_path = tmp_path / "legacy_profiles.json"
    legacy_path.write_text(
        json.dumps({"10002": {"user_id": "10002", "nickname": "老用户"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(up_mod, "PROFILES_FILE", str(legacy_path))
    reloaded = UserProfileManager()
    assert reloaded.peek("10002").nickname == "老用户"


def test_long_term_store_matches_schema(tmp_path):
    from joha.memory import long_term as lt_mod

    path = tmp_path / "long_term.json"
    mem = lt_mod.LongTermMemory(path=str(path))
    item = mem.remember("我叫小明", scope="user", scope_id="10001", user_id="10001")

    assert dossier_mod.validate_with_schema(item, dossier_mod.LONG_TERM_ITEM_SCHEMA) == []
    store = json.loads(path.read_text(encoding="utf-8"))
    assert dossier_mod.validate_with_schema(store, dossier_mod.LONG_TERM_STORE_SCHEMA) == []


def test_profile_command_json_output(manager, memory, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    _prepare(manager, memory)

    from joha.commands.commands_user import cmd_profile

    out = asyncio.run(cmd_profile(
        userid="10001", group_id=0, bot_api=None, reply_message_id=0,
        args=["/画像", "10001", "json"],
    ))
    dossier = json.loads(out)
    assert dossier["user_id"] == "10001"
    assert dossier_mod.validate_dossier(dossier) == []
    assert any("我叫小明" in m["content"] for m in dossier["memories"])


def test_update_fields_and_set_profile_command(manager, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)

    from joha.commands.commands_admin import cmd_set_profile

    ok_out = asyncio.run(cmd_set_profile(
        userid="1", group_id=0, bot_api=None, reply_message_id=0,
        args=["/设置画像", "10001", "标签", "学霸、夜猫子"],
    ))
    assert ok_out.startswith("✅")
    assert manager.peek("10001").tags == ["学霸", "夜猫子"]

    asyncio.run(cmd_set_profile(
        userid="1", group_id=0, bot_api=None, reply_message_id=0,
        args=["/设置画像", "10001", "风格", "casual"],
    ))
    asyncio.run(cmd_set_profile(
        userid="1", group_id=0, bot_api=None, reply_message_id=0,
        args=["/设置画像", "10001", "拉黑"],
    ))
    p = manager.peek("10001")
    assert p.preferred_style == "casual"
    assert p.is_blocked is True

    bad_out = asyncio.run(cmd_set_profile(
        userid="1", group_id=0, bot_api=None, reply_message_id=0,
        args=["/设置画像", "10001", "不存在字段", "x"],
    ))
    assert bad_out.startswith("❌")

    # 校验失败时不发生部分写入
    ok, _ = manager.update_fields("10001", {"tags": ["新标签"], "preferred_style": "invalid"})
    assert ok is False
    assert manager.peek("10001").tags == ["学霸", "夜猫子"]


def test_tool_json_format_matches_schema(manager, memory, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    _prepare(manager, memory)

    from joha.tools.user_profile.core import run_user_profile

    result = run_user_profile(query="小明", group_id="g1", format="json")
    assert result.ok
    dossier = json.loads(result.content)
    assert dossier_mod.validate_dossier(dossier) == []
    assert dossier["identity"]["nickname"] == "小明"


def test_style_merged_into_profile_text_and_alias(manager, memory, fake_style, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    _prepare(manager, memory)

    from joha.commands.command_registry import get_command_registry
    from joha.commands.commands_user import cmd_profile

    out = asyncio.run(cmd_profile(
        userid="10001", group_id=0, bot_api=None, reply_message_id=0, args=["/画像"],
    ))
    for expected in (
        "聊天风格",
        "消息数：120",
        "语气词：啊、吧",
        "句子类型：陈述(90)、提问(20)、感叹(10)",
        "标点习惯：波浪号~、感叹号!",
        "中英混用：6%",
        "网络用语：是（666）",
        "正式程度：比较随意",
        "幽默风格：幽默感强",
        "情感倾向：中性",
        "活跃时段：晚上",
        "常用词汇：开黑、吃饭",
    ):
        assert expected in out, expected

    # 旧 /风格 已是 /画像 的别名
    meta = get_command_registry().get("/风格")
    assert meta is not None
    assert meta.name == "/画像"
