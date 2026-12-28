"""画像命令的目标解析测试：支持 QQ 号 / 昵称 / @ 读取。"""
from __future__ import annotations

import asyncio
import json

import pytest

from joha.managers import user_profile as up_mod
from joha.managers.user_profile import UserProfileManager


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setattr(up_mod, "PROFILES_FILE", str(tmp_path / "user_profiles.json"))
    monkeypatch.setattr(up_mod, "PROFILES_DIR", str(tmp_path))
    mgr = UserProfileManager()
    monkeypatch.setattr(up_mod, "user_profile_manager", mgr)
    return mgr


def _run_profile(**kwargs):
    from joha.commands.commands_user import cmd_profile

    kwargs.setdefault("bot_api", None)
    kwargs.setdefault("reply_message_id", 0)
    return asyncio.run(cmd_profile(**kwargs))


def test_profile_command_reads_by_nickname(manager):
    manager.observe("10001", nickname="小明", group_id="g1")
    manager.record_message("10001", "你好", group_id="g1")

    out = _run_profile(userid="99999", group_id="g1", args=["/画像", "小明"])

    assert "小明" in out
    assert "QQ 10001" in out


def test_profile_command_reads_by_at(manager):
    manager.observe("10002", nickname="小红", group_id="g1")
    manager.record_message("10002", "你好", group_id="g1")

    out = _run_profile(
        userid="99999", group_id="g1", args=["/画像"], at_user_ids=["10002"],
    )

    assert "小红" in out
    assert "QQ 10002" in out


def test_profile_command_at_with_json(manager):
    manager.observe("10002", nickname="小红", group_id="g1")
    manager.record_message("10002", "你好", group_id="g1")

    out = _run_profile(
        userid="99999", group_id="g1", args=["/画像", "json"], at_user_ids=["10002"],
    )

    dossier = json.loads(out)
    assert dossier["user_id"] == "10002"
    assert dossier["identity"]["nickname"] == "小红"


def test_profile_command_reports_ambiguous_nickname(manager):
    manager.observe("10001", nickname="小明", group_id="g1")
    manager.observe("10002", nickname="小红", group_id="g1")

    out = _run_profile(userid="99999", group_id="g1", args=["/画像", "小"])

    assert "找到 2 位匹配" in out
    assert "10001" in out
    assert "10002" in out


def test_profile_command_nickname_not_found(manager):
    out = _run_profile(userid="99999", group_id="g1", args=["/画像", "不存在"])

    assert "没找到匹配" in out


def test_command_registry_forwards_at_user_ids(manager):
    manager.observe("10002", nickname="小红", group_id="g1")
    manager.record_message("10002", "你好", group_id="g1")

    from joha.commands.command_registry import get_command_registry
    from joha.commands.commands_user import cmd_profile  # noqa: F401 - 确保命令已注册

    registry = get_command_registry()
    out = asyncio.run(registry.dispatch(
        "/画像", ["/画像"], "99999", "g1", None, at_user_ids=["10002"],
    ))
    assert "QQ 10002" in out
