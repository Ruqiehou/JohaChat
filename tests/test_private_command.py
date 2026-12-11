"""私聊命令通道测试：命令按会话路由、群作用域命令在私聊被拒绝。"""
import asyncio
import importlib

import pytest

from joha.commands.command_registry import CommandRegistry

private_mod = importlib.import_module("joha.engine.private_chat")
registry_mod = importlib.import_module("joha.commands.command_registry")


class FakeAPI:
    def __init__(self):
        self.group_msgs = []
        self.private_msgs = []

    async def send_group_message(self, group_id=None, message="", reply_message_id=None):
        self.group_msgs.append((group_id, message))

    async def send_private_message(self, user_id=None, message="", reply_message_id=None):
        self.private_msgs.append((user_id, message))


class FakeEvent:
    def __init__(self, user_id, text, message_id=1):
        self.user_id = user_id
        self.message_id = message_id
        self.message = type("Msg", (), {"plain_text": text})()


def _registry():
    reg = CommandRegistry()

    @reg.register("/测试", group_scoped=True, description="群作用域命令", category="general")
    async def cmd_group_only(group_id: int, **kwargs):
        return f"群{group_id} 已处理"

    @reg.register("/管理", admin_only=True, description="管理员命令", category="admin")
    async def cmd_admin_only(**kwargs):
        return "管理员已处理"

    @reg.register("/普通", description="普通命令")
    async def cmd_plain(**kwargs):
        return f"priv={kwargs.get('private_user_id')}"

    return reg


def test_reply_routes_by_session_type():
    api = FakeAPI()
    reg = CommandRegistry()

    asyncio.run(reg.reply(api, "群消息", group_id=123))
    asyncio.run(reg.reply(api, "私聊消息", private_user_id=456))

    assert api.group_msgs == [(123, "群消息")]
    assert api.private_msgs == [(456, "私聊消息")]


def test_group_scoped_command_rejected_in_private():
    reg = _registry()
    api = FakeAPI()

    result = asyncio.run(
        reg.dispatch("/测试", ["/测试"], "1", None, api, private_user_id=777)
    )

    assert result == ""
    assert api.private_msgs == [(777, "❌ 该命令需在群内使用")]
    assert api.group_msgs == []


def test_group_scoped_command_allowed_in_group():
    reg = _registry()
    api = FakeAPI()

    result = asyncio.run(reg.dispatch("/测试", ["/测试"], "1", 42, api))

    assert result == "群42 已处理"


def test_admin_only_command_rejects_non_admin_in_private(monkeypatch):
    reg = _registry()
    api = FakeAPI()
    monkeypatch.setattr("joha.commands.commands.is_admin", lambda uid: False)

    result = asyncio.run(
        reg.dispatch("/管理", ["/管理"], "1", None, api, private_user_id=777)
    )

    assert result == ""
    assert api.private_msgs == [(777, "❌ 该命令仅管理员可用")]


def test_private_user_id_passed_to_var_kwargs_handler():
    reg = _registry()
    api = FakeAPI()

    result = asyncio.run(
        reg.dispatch("/普通", ["/普通"], "1", None, api, private_user_id=888)
    )

    assert result == "priv=888"


def _register_global():
    """把测试命令注册到全局注册表，走真实 handle_command 链路。"""
    reg = registry_mod.get_command_registry()
    if reg.has("/普通"):
        return reg

    @reg.register("/普通", description="普通命令")
    async def cmd_plain(**kwargs):
        return f"priv={kwargs.get('private_user_id')}"

    @reg.register("/测试", group_scoped=True, description="群作用域命令")
    async def cmd_group_only(group_id: int, **kwargs):
        return f"群{group_id} 已处理"

    return reg


def test_private_chat_runs_command_before_ai(monkeypatch, tmp_path):
    whitelist = tmp_path / "private_chat.json"
    whitelist.write_text('{"enabled": true, "users": []}', encoding="utf-8")
    service = private_mod.PrivateChatService(str(whitelist))

    _register_global()
    monkeypatch.setattr(private_mod, "is_admin", lambda uid: True)
    monkeypatch.setattr("joha.commands.commands.is_admin", lambda uid: True)

    api = FakeAPI()
    event = FakeEvent(10001, "/普通")

    asyncio.run(service.handle(event, api))

    assert api.private_msgs == [(10001, "priv=10001")]
    assert api.group_msgs == []


def test_private_chat_rejects_group_scoped_command(monkeypatch, tmp_path):
    whitelist = tmp_path / "private_chat.json"
    whitelist.write_text('{"enabled": true, "users": ["10001"]}', encoding="utf-8")
    service = private_mod.PrivateChatService(str(whitelist))

    _register_global()
    monkeypatch.setattr(private_mod, "is_admin", lambda uid: True)
    monkeypatch.setattr("joha.commands.commands.is_admin", lambda uid: True)

    api = FakeAPI()

    asyncio.run(service.handle(FakeEvent(10001, "/测试"), api))

    assert api.private_msgs == [(10001, "❌ 该命令需在群内使用")]
    assert api.group_msgs == []


def test_private_chat_ignores_non_admin_non_whitelisted(monkeypatch, tmp_path):
    whitelist = tmp_path / "private_chat.json"
    whitelist.write_text('{"enabled": true, "users": []}', encoding="utf-8")
    service = private_mod.PrivateChatService(str(whitelist))

    monkeypatch.setattr(private_mod, "is_admin", lambda uid: False)
    api = FakeAPI()

    asyncio.run(service.handle(FakeEvent(20002, "/普通"), api))

    assert api.private_msgs == []
    assert api.group_msgs == []
