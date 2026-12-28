"""群档案标准 JSON（group_dossier）与群记忆 Schema 测试。"""
from __future__ import annotations

import asyncio
import importlib
import json

import pytest

from joha.managers import group_dossier as gd_mod
from joha.managers import user_profile as up_mod
from joha.managers.user_profile import UserProfileManager
from joha.schemas.loader import load_schema, validate_with_schema


@pytest.fixture
def env(tmp_path, monkeypatch):
    """把群档案依赖的全局管理器全部换成隔离的测试数据。"""
    # 用户画像
    monkeypatch.setattr(up_mod, "PROFILES_FILE", str(tmp_path / "user_profiles.json"))
    manager = UserProfileManager()
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)

    # 长期记忆
    lt_mod = importlib.import_module("joha.memory.long_term")
    memory = lt_mod.LongTermMemory(path=str(tmp_path / "long_term.json"))
    monkeypatch.setattr(lt_mod, "long_term_memory", memory)

    # 群记忆
    gm_mod = importlib.import_module("joha.managers.group_memory")

    class FakeGroupMemory:
        def __init__(self, gid):
            self.gid = str(gid)

        def get(self):
            if self.gid == "g1":
                return {
                    "group_id": "g1",
                    "summary": "群内主要聊技术",
                    "topics": ["AI", "语音"],
                    "facts": ["群约定：周五开黑"],
                    "updated_at": "2026-12-14 20:00:00",
                    "version": 1,
                }
            return {
                "group_id": self.gid, "summary": "", "topics": [],
                "facts": [], "updated_at": "", "version": 1,
            }

    class FakeGroupMemoryManager:
        def _get_instance(self, gid, persona=""):
            return FakeGroupMemory(gid)

        def get_any(self, gid):
            return FakeGroupMemory(gid).get()

    monkeypatch.setattr(gm_mod, "group_memory_manager", FakeGroupMemoryManager())

    # 人设
    persona_mod = importlib.import_module("joha.managers.persona_manager")

    class FakePersona:
        def get_bindings(self):
            return {"g1": "rqh"}

        def resolve_persona(self, group_id=None):
            if str(group_id) == "g1":
                return {"name": "rqh", "display_name": "汝且候"}
            return {"name": "joha", "display_name": "Joha"}

    monkeypatch.setattr(persona_mod, "persona_manager", FakePersona())

    # 配置 / 群模式
    config_mod = importlib.import_module("joha.config.config_manager")

    class FakeConfig:
        def get(self, key, default=None):
            return {"bot.mode": "passive"}.get(key, default)

    monkeypatch.setattr(config_mod, "config", FakeConfig())

    gmode_mod = importlib.import_module("joha.managers.group_mode")

    class FakeGroupMode:
        def get_all_modes(self):
            return {"g1": "active"}

    monkeypatch.setattr(gmode_mod, "group_mode_config", FakeGroupMode())

    # 群状态
    gs_mod = importlib.import_module("joha.decision.group_state")
    state = gs_mod.GroupState("g1")
    state.total_messages = 10
    state.bot_replies = 3
    state.last_active_ts = 1797000000.0
    state.persistent_topics = {"AI": 4, "语音": 2}

    class FakeGroupState:
        def peek(self, gid):
            return state if str(gid) == "g1" else None

    monkeypatch.setattr(gs_mod, "group_state_manager", FakeGroupState())

    # 自主活跃度
    act_mod = importlib.import_module("joha.decision.activity")

    class FakeBias:
        enabled = True
        energy = 0.6
        talkativeness = 0.4
        mood = "开心"
        logit_bonus = 0.1
        threshold_delta = -0.05
        cooldown_scale = 1.0

    class FakeActivity:
        def bias(self, gid):
            return FakeBias()

        def snapshot(self, gid):
            return 0.6, 0.4

    monkeypatch.setattr(act_mod, "activity_controller", FakeActivity())

    # 群对话流水
    conv_mod = importlib.import_module("joha.managers.group_conversation")
    records = [
        {"role": "user", "user_id": "10001", "message": "hi",
         "timestamp": "2026-12-14 19:00:00"},
        {"role": "user", "user_id": "10002", "message": "hello",
         "timestamp": "2026-12-14 19:01:00"},
        {"role": "assistant", "user_id": "bot", "message": "yo",
         "timestamp": "2026-12-14 19:02:00"},
    ]

    class FakeConversation:
        def get_recent_messages(self, gid, limit=30):
            return records if str(gid) == "g1" else []

    monkeypatch.setattr(conv_mod, "group_conversation", FakeConversation())

    # 示例数据
    manager.observe("10001", nickname="小明", group_id="g1")
    manager.record_message("10001", "今晚开会", group_id="g1")
    memory.remember("本群周五开黑", scope="group", scope_id="g1")
    memory.remember("我叫小明", scope="user", scope_id="10001")

    return {"manager": manager, "memory": memory}


def test_group_schemas_are_valid_json_schema():
    from jsonschema import Draft202012Validator

    for name in (gd_mod.GROUP_DOSSIER_SCHEMA, gd_mod.GROUP_MEMORY_SCHEMA):
        Draft202012Validator.check_schema(load_schema(name))


def test_build_group_dossier_matches_schema(env):
    dossier = gd_mod.build_group_dossier("g1")

    assert gd_mod.validate_group_dossier(dossier) == []
    assert dossier["schema_version"] == gd_mod.GROUP_DOSSIER_SCHEMA_VERSION
    assert dossier["group_id"] == "g1"
    assert dossier["persona"] == {
        "name": "rqh", "display_name": "汝且候", "source": "group_binding",
    }
    assert dossier["mode"] == {"value": "active", "source": "group"}
    assert dossier["memory"]["summary"] == "群内主要聊技术"
    assert dossier["memory"]["topics"] == ["AI", "语音"]
    assert [item["content"] for item in dossier["long_term"]] == ["本群周五开黑"]
    assert dossier["stats"]["total_messages"] == 10
    assert dossier["stats"]["top_topics"][0] == {"topic": "AI", "count": 4}
    assert dossier["autonomy"]["mood"] == "开心"
    assert dossier["autonomy"]["enabled"] is True
    assert [m["nickname"] for m in dossier["members"]] == ["小明"]
    assert dossier["conversation"] == {
        "stored_messages": 3,
        "unique_users": 2,
        "last_message_at": "2026-12-14 19:02:00",
    }

    text = gd_mod.format_group_dossier_text(dossier)
    assert "群 g1 档案" in text
    assert "汝且候" in text
    assert "群约定：周五开黑" in text
    parsed = json.loads(gd_mod.group_dossier_to_json("g1"))
    assert parsed["group_id"] == "g1"


def test_unknown_group_has_no_data(env):
    dossier = gd_mod.build_group_dossier("99999")

    assert gd_mod.validate_group_dossier(dossier) == []
    assert gd_mod.has_group_dossier_data(dossier) is False
    assert dossier["mode"] == {"value": "passive", "source": "global"}
    assert dossier["stats"]["total_messages"] == 0
    assert dossier["stats"]["last_active_ts"] == 0.0
    assert dossier["conversation"]["stored_messages"] == 0


def test_group_dossier_command_json_and_text(env):
    from joha.commands.commands_user import cmd_group_dossier

    out_json = asyncio.run(cmd_group_dossier(
        userid="1", group_id="g1", bot_api=None, reply_message_id=0,
        args=["/群档案", "json"],
    ))
    dossier = json.loads(out_json)
    assert dossier["group_id"] == "g1"
    assert gd_mod.validate_group_dossier(dossier) == []

    out_text = asyncio.run(cmd_group_dossier(
        userid="1", group_id="g1", bot_api=None, reply_message_id=0,
        args=["/群档案"],
    ))
    assert out_text.startswith("🏠 群 g1 档案")

    out_empty = asyncio.run(cmd_group_dossier(
        userid="1", group_id="99999", bot_api=None, reply_message_id=0,
        args=["/群档案"],
    ))
    assert "还没有档案数据" in out_empty


def test_group_profile_tool(env):
    from joha.tools.group_profile.core import run_group_profile

    result = run_group_profile(group_id="g1", format="json")
    assert result.ok
    dossier = json.loads(result.content)
    assert gd_mod.validate_group_dossier(dossier) == []

    text = run_group_profile(group_id="g1", format="text")
    assert text.ok and "群 g1 档案" in text.content

    no_group = run_group_profile(group_id=None)
    assert no_group.ok is False
    assert "仅限群聊" in no_group.content


def test_group_memory_file_matches_schema(tmp_path, monkeypatch):
    gm_mod = importlib.import_module("joha.managers.group_memory")
    monkeypatch.setattr(gm_mod, "MEMORY_DIR", str(tmp_path))

    memory = gm_mod.GroupMemory("g1")
    memory.update_summary("群内聊技术")
    memory.update_topics(["AI", "语音"])
    memory.add_fact("群约定：周五开黑")

    data = memory.get()
    assert validate_with_schema(data, gd_mod.GROUP_MEMORY_SCHEMA) == []
    saved = json.loads((tmp_path / "group_g1.json").read_text(encoding="utf-8"))
    assert validate_with_schema(saved, gd_mod.GROUP_MEMORY_SCHEMA) == []
