"""活人感与画像上下文注入测试。"""
from __future__ import annotations

import importlib

import pytest

from joha.managers import user_profile as up_mod
from joha.managers.user_profile import UserProfileManager
from joha.messaging.message_builder import MessageBuilder


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "PROFILES_FILE", str(tmp_path / "user_profiles.json"))
    monkeypatch.setattr(up_mod, "PROFILES_DIR", str(tmp_path))
    mgr = UserProfileManager()
    monkeypatch.setattr(up_mod, "user_profile_manager", mgr)
    return mgr


@pytest.fixture
def memory(tmp_path, monkeypatch):
    lt_mod = importlib.import_module("joha.memory.long_term")
    mem = lt_mod.LongTermMemory(path=str(tmp_path / "long_term.json"))
    monkeypatch.setattr(lt_mod, "long_term_memory", mem)
    return mem


def test_builder_injects_scene_memories_and_profile_rules(manager, memory):
    manager.observe("10001", nickname="小明", group_id="g1")
    manager.record_message("10001", "今天好累", group_id="g1")
    memory.remember("我喜欢喝大冰红茶", scope="user", scope_id="10001", kind="preference")
    memory.remember("本群周五开黑", scope="group", scope_id="g1")

    builder = MessageBuilder(
        user_profile_manager=manager,
        long_term_memory=memory,
        group_conversation=None,
    )
    messages = builder.build("10001", "又熬夜了", include_style=False)
    system = messages[0]["content"]

    assert "当前场景" in system
    assert "像发微信一样说话" in system
    assert "当前发言人的长期记忆" in system
    assert "我喜欢喝大冰红茶" in system
    assert "本群周五开黑" not in system  # 只稳定注入用户级记忆
    assert "使用档案的规则" in system
    assert "不背档案、不罗列统计" in system
    assert "小明" in system


def test_builder_injects_related_members_profiles(manager, memory):
    manager.observe("10002", nickname="小王", group_id="g1")
    manager.update_fields("10002", {"interests": ["篮球"], "tags": ["夜猫子"]})

    class FakePersona:
        def resolve_persona(self, group_id, persona_name=None):
            return {"name": "joha", "display_name": "Joha", "system_prompt": "你是Joha"}

    class FakeGroupMemory:
        def get_memory_block(self, group_id, persona=""):
            return ""

    class FakeWorkingMemory:
        def build_block(self, group_id, user_id, persona=None):
            return ""

        def snapshot(self, group_id, user_id, persona=None, limit=40):
            return {
                "window": 3,
                "speakers": {"10001": 2, "10002": 1, "10003": 1},
                "bot_count": 0,
                "last_bot_reply": "",
                "last_bot_seconds_ago": None,
                "pending_questions": [],
                "current_user_recent": [],
            }

    class FakeConversation:
        def get_context(self, group_id, limit=30, persona=None):
            return []

    builder = MessageBuilder(
        style_learner=None,
        group_conversation=FakeConversation(),
        persona_manager=FakePersona(),
        group_memory=FakeGroupMemory(),
        working_memory=FakeWorkingMemory(),
        long_term_memory=memory,
        user_profile_manager=manager,
    )
    messages = builder.build("10001", "你们在聊啥", group_id="g1", include_style=False)
    system = messages[0]["content"]

    assert "近期发言的群友" in system
    assert "小王（QQ 10002）" in system
    assert "篮球" in system
    assert "夜猫子" in system


def test_learning_service_writes_explicit_memory_to_profile(manager, memory, monkeypatch):
    ls_mod = importlib.import_module("joha.engine.learning_service")
    monkeypatch.setattr(ls_mod, "long_term_memory", memory)

    from joha.engine.learning_service import LearningService

    LearningService._remember_explicit("10001", "我喜欢喝大冰红茶", "g1")
    LearningService._remember_explicit("10001", "我讨厌香菜", "g1")
    LearningService._remember_explicit("10001", "我叫小明", "g1")
    LearningService._remember_explicit("10001", "我喜欢你", "g1")

    profile = manager.peek("10001")
    assert "喝大冰红茶" in profile.interests
    assert "不喜欢香菜" in profile.tags
    assert "自称小明" in profile.tags
    assert "你" not in profile.interests
