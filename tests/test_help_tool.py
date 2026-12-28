"""帮助目录与分类帮助测试。"""
from __future__ import annotations

import asyncio

from joha.commands.commands import normalize_fallback_command
from joha.tools.help.core import (
    render_admin,
    render_overview,
    render_public,
    run_help,
)


def test_overview_points_to_three_sections():
    text = render_overview()
    for expected in ("帮助 公共", "帮助 管理", "帮助 工具"):
        assert expected in text


def test_public_and_admin_sections():
    pub = render_public()
    assert "/画像" in pub
    assert "/群档案" in pub
    assert "/群状态" in pub
    assert "/设置画像" not in pub

    adm = render_admin()
    assert "/设置画像" in adm
    assert "/绑定人设" in adm
    assert "/模式" in adm


def test_admin_help_requires_admin():
    denied = run_help("管理", is_admin=False)
    assert "仅管理员可见" in denied.content

    allowed = run_help("管理", is_admin=True)
    assert "/设置画像" in allowed.content


def test_unknown_section_returns_overview():
    result = run_help("不存在")
    assert "没有这个帮助分类" in result.content
    assert "帮助 公共" in result.content


def test_tool_section_lists_enabled_tools():
    from joha.runtime.tool_registry import get_tool_registry

    get_tool_registry().auto_discover()
    text = run_help("工具").content

    assert "工具帮助" in text
    assert "/help" in text
    assert "/用户画像" in text or "/user_profile" in text
    assert "/user_profile" in text


def test_help_command_overview_and_sections(monkeypatch):
    import joha.commands.commands as cmd_mod
    from joha.commands.commands_admin import cmd_help

    monkeypatch.setattr(cmd_mod, "is_admin", lambda uid: False)

    overview = asyncio.run(cmd_help(
        userid="1", group_id=1, bot_api=None, reply_message_id=0, args=["/帮助"],
    ))
    assert "帮助 公共" in overview
    assert "帮助 管理" in overview
    assert "帮助 工具" in overview

    public = asyncio.run(cmd_help(
        userid="1", group_id=1, bot_api=None, reply_message_id=0, args=["/帮助", "公共"],
    ))
    assert "/画像" in public

    admin = asyncio.run(cmd_help(
        userid="1", group_id=1, bot_api=None, reply_message_id=0, args=["/帮助", "管理"],
    ))
    assert "仅管理员可见" in admin


def test_help_prefix_normalizes_without_slash():
    assert normalize_fallback_command("帮助") == "/帮助"
    assert normalize_fallback_command("帮助 公共") == "/帮助 公共"
    assert normalize_fallback_command("帮助 管理") == "/帮助 管理"
    assert normalize_fallback_command("帮助 工具") == "/帮助 工具"
