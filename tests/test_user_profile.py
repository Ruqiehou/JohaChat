"""用户画像 / 群友档案功能测试。"""
from __future__ import annotations

import asyncio

import pytest

from joha.managers import user_profile as up_mod
from joha.managers.user_profile import UserProfileManager


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "PROFILES_FILE", str(tmp_path / "user_profiles.json"))
    monkeypatch.setattr(up_mod, "PROFILES_DIR", str(tmp_path))
    return UserProfileManager()


def test_observe_sets_nickname_and_group(manager):
    manager.observe("10001", nickname="小明", group_id="g1")

    profile = manager.peek("10001")
    assert profile.nickname == "小明"
    assert profile.groups == ["g1"]
    assert manager.label("10001") == "用户小明(10001)"
    # 未知用户只读查询不创建档案
    assert manager.peek("99999") is None
    assert manager.label("99999") == "用户99999"


def test_observe_persists(manager):
    manager.observe("10001", nickname="小明", group_id="g1")
    manager.save_all()

    reloaded = UserProfileManager()
    assert reloaded.peek("10001").nickname == "小明"


def test_set_nickname_only_when_changed(manager):
    manager.set_nickname("10001", "小明")
    manager.save_all()
    assert manager._dirty == set()

    manager.set_nickname("10001", "小明")
    assert manager._dirty == set()

    manager.set_nickname("10001", "")
    assert manager.peek("10001").nickname == "小明"


def test_build_profile_prompt_includes_profile(manager):
    manager.observe("10001", nickname="小明", group_id="g1")
    manager.record_message("10001", "今晚吃什么？", group_id="g1")

    block = manager.build_profile_prompt("10001")
    assert "当前发言人档案" in block
    assert "小明" in block
    assert "10001" in block

    assert manager.build_profile_prompt("99999") == ""


def test_search_and_list_users(manager):
    manager.observe("10001", nickname="小明", group_id="g1")
    manager.observe("10002", nickname="大明", group_id="g2")
    manager.observe("10003", nickname="小红", group_id="g1")
    for uid, count in (("10001", 5), ("10002", 3), ("10003", 1)):
        gid = "g2" if uid == "10002" else "g1"
        for _ in range(count):
            manager.record_message(uid, "hi", group_id=gid)

    hits = manager.search_users("明", group_id="g1", limit=5)
    # 本群成员优先，其次按消息数
    assert [p.user_id for p in hits] == ["10001", "10002"]

    rows = manager.list_users(group_id="g1")
    assert [r["user_id"] for r in rows] == ["10001", "10003"]


def test_long_term_user_label_uses_nickname(tmp_path, manager, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    from joha.memory.long_term import LongTermMemory

    manager.observe("10001", nickname="小明", group_id="g1")
    memory = LongTermMemory(path=str(tmp_path / "long_term.json"))
    memory.remember("我叫小明", scope="user", scope_id="10001")

    block = memory.build_block("我叫什么", group_id="g1", user_id="10001")
    assert "用户小明(10001)：我叫小明" in block
    assert [item["content"] for item in memory.list_user_items("10001")] == ["我叫小明"]
    assert memory.list_user_items("99999") == []


def test_group_conversation_context_uses_nickname(tmp_path, manager, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    from joha.managers import group_conversation as gc_mod

    monkeypatch.setattr(gc_mod, "CONVERSATIONS_DIR", str(tmp_path))
    gc = gc_mod.GroupConversationManager()
    manager.observe("10001", nickname="小明", group_id="g1")
    gc.add_user_message("g1", "10001", "大家好")

    ctx = gc.get_context("g1", limit=5)
    assert ctx[0]["content"] == "[用户小明(10001)] 大家好"


def test_user_profile_tool_query(tmp_path, manager, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    from joha.memory import long_term as lt_mod

    memory = lt_mod.LongTermMemory(path=str(tmp_path / "long_term.json"))
    memory.remember("我喜欢吃辣的", scope="user", scope_id="10001", kind="preference")
    monkeypatch.setattr(lt_mod, "long_term_memory", memory)

    from joha.tools.user_profile.core import run_user_profile

    manager.observe("10001", nickname="小明", group_id="g1")
    manager.record_message("10001", "喜欢吃什么？", group_id="g1")

    result = run_user_profile(query="小明", group_id="g1")
    assert result.ok
    assert "小明" in result.content
    assert "我喜欢吃辣的" in result.content

    listing = run_user_profile(query="", group_id="g1")
    assert "小明" in listing.content

    missing = run_user_profile(query="不存在的人", group_id="g1")
    assert "没找到" in missing.content


def test_message_builder_injects_profile_prompt():
    from joha.messaging.message_builder import MessageBuilder

    class FakeProfiles:
        def build_profile_prompt(self, user_id):
            return f"【当前发言人档案】\n- 身份：小明（QQ {user_id}）"

    builder = MessageBuilder(user_profile_manager=FakeProfiles())
    messages = builder.build("10001", "你好", include_style=False)
    system = messages[0]["content"]
    assert "当前发言人档案" in system
    assert "小明" in system


def test_profile_command_shows_memories(tmp_path, manager, monkeypatch):
    monkeypatch.setattr(up_mod, "user_profile_manager", manager)
    from joha.memory import long_term as lt_mod

    memory = lt_mod.LongTermMemory(path=str(tmp_path / "long_term.json"))
    memory.remember("我叫小明", scope="user", scope_id="10001")
    monkeypatch.setattr(lt_mod, "long_term_memory", memory)

    from joha.commands.commands_user import cmd_profile

    manager.observe("10001", nickname="小明", group_id="g1")
    manager.record_message("10001", "你好", group_id="g1")

    out = asyncio.run(cmd_profile(
        userid="10001", group_id=0, bot_api=None, reply_message_id=0, args=["/画像"],
    ))
    assert "长期记忆" in out
    assert "我叫小明" in out
    assert "小明" in out
