"""QQ 消息收发页工具测试。"""
from __future__ import annotations

import asyncio
import socket
from types import SimpleNamespace

import aiohttp

from joha.tools.qq_web import server as srv_mod
from joha.tools.qq_web.server import QQWebServer, event_payload, merge_messages, normalize_history


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class FakeAPI:
    def __init__(self):
        self.sent = []
        self.calls = []

    async def call(self, action, params=None):
        self.calls.append((action, params))
        if action == "get_group_list":
            return [{"group_id": 123, "group_name": "测试群"}]
        if action == "get_friend_list":
            return [{"user_id": 456, "nickname": "好友甲"}]
        if action == "get_group_msg_history":
            return {"messages": [{
                "message_id": 1,
                "user_id": 10001,
                "time": 1797000000,
                "sender": {"nickname": "小明", "card": "小明"},
                "message": [{"type": "text", "data": {"text": "历史消息"}}],
            }]}
        if action == "get_friend_msg_history":
            return {"messages": [{
                "message_id": 2,
                "user_id": 456,
                "time": 1797000001,
                "sender": {"nickname": "好友甲"},
                "message": "私聊历史",
            }]}
        return {}

    async def send_group_message(self, group_id, message, **kwargs):
        self.sent.append(("group", group_id, message))
        return {"message_id": 88}

    async def send_private_message(self, user_id, message, **kwargs):
        self.sent.append(("private", user_id, message))
        return {"message_id": 89}


class FakeAdapter:
    def __init__(self):
        self.client = SimpleNamespace(connected=True)
        self.group_handlers = []
        self.private_handlers = []

    def on_group_message(self):
        def deco(fn):
            self.group_handlers.append(fn)
            return fn
        return deco

    def on_private_message(self):
        def deco(fn):
            self.private_handlers.append(fn)
            return fn
        return deco


def test_default_port_is_12345():
    assert srv_mod.PORT == 12345
    assert QQWebServer().port == 12345


def test_event_payload_and_history_normalization(monkeypatch):
    monkeypatch.setattr(srv_mod, "_bot_uin", lambda: "999")
    event = SimpleNamespace(
        message_id=77, user_id=10001, user_name="小明", time=1797000100, self_id=999,
        message=SimpleNamespace(plain_text="实时消息"), raw_message="实时消息",
    )
    payload = event_payload(event, "group")
    assert payload["id"] == "77"
    assert payload["sender_name"] == "小明"
    assert payload["text"] == "实时消息"
    assert payload["is_self"] is False

    history = normalize_history({"messages": [{
        "message_id": 5,
        "user_id": 999,
        "time": 1797000002,
        "sender": {"nickname": "机器人"},
        "message": [{"type": "image", "data": {"file": "x.png"}}],
    }]}, "group", "123")
    assert history[0]["text"] == "[图片]"
    assert history[0]["is_self"] is True

    merged = merge_messages(
        [{"id": "1", "time": 2, "text": "新"}],
        [{"id": "1", "time": 2, "text": "新"}, {"id": "2", "time": 1, "text": "旧"}],
    )
    assert [m["id"] for m in merged] == ["2", "1"]


def test_qq_web_server_end_to_end(monkeypatch):
    port = _free_port()
    api = FakeAPI()
    adapter = FakeAdapter()
    monkeypatch.setattr(srv_mod, "_get_api", lambda: api)
    monkeypatch.setattr(srv_mod, "_get_adapter", lambda: adapter)
    monkeypatch.setattr(srv_mod, "_adapter_connected", lambda: True)
    monkeypatch.setattr(srv_mod, "_bot_uin", lambda: "999")
    monkeypatch.setattr(srv_mod, "_backend_name", lambda: "snowluma")
    monkeypatch.setattr(srv_mod, "_active_instance", lambda: "main")

    async def scenario():
        server = QQWebServer(port=port)
        started = await server.start()
        assert f"127.0.0.1:{port}" in started
        assert len(adapter.group_handlers) == 1
        assert len(adapter.private_handlers) == 1

        base = f"http://127.0.0.1:{port}"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(base + "/") as resp:
                    html = await resp.text()
                    assert resp.status == 200
                    assert "SnowLuma" in html

                async with session.get(base + "/api/status") as resp:
                    status = await resp.json()
                    assert status["ok"] is True
                    assert status["connected"] is True
                    assert status["backend"] == "snowluma"
                    assert status["instance"] == "main"

                async with session.get(base + "/api/conversations") as resp:
                    conv = await resp.json()
                    ids = {c["id"] for c in conv["conversations"]}
                    assert "group:123" in ids
                    assert "private:456" in ids

                async with session.get(
                    base + "/api/history", params={"conversation": "group:123"},
                ) as resp:
                    hist = await resp.json()
                    assert hist["source"] == "snowluma"
                    assert any(m["text"] == "历史消息" for m in hist["messages"])

                async with session.get(
                    base + "/api/history", params={"conversation": "private:456"},
                ) as resp:
                    hist = await resp.json()
                    assert any(m["text"] == "私聊历史" for m in hist["messages"])

                async with session.ws_connect(base + "/ws") as ws:
                    hello = await ws.receive_json()
                    assert hello["type"] == "hello"
                    fake_event = SimpleNamespace(
                        group_id=123, user_id=10001, user_name="小明", message_id=77,
                        time=1797000100, self_id=999,
                        message=SimpleNamespace(plain_text="实时消息"),
                        raw_message="实时消息",
                    )
                    await adapter.group_handlers[0](fake_event)
                    data = await asyncio.wait_for(ws.receive_json(), timeout=5)
                    assert data["type"] == "message"
                    assert data["conversation"] == "group:123"
                    assert data["message"]["text"] == "实时消息"

                async with session.post(
                    base + "/api/send",
                    json={"conversation": "group:123", "text": "你好"},
                ) as resp:
                    sent = await resp.json()
                    assert sent["ok"] is True
                    assert sent["message"]["is_self"] is True
                assert api.sent == [("group", 123, "你好")]

            stopped = await server.stop()
            assert "已停止" in stopped
            assert server.running is False
        finally:
            await server.stop()

    asyncio.run(scenario())


def test_qq_web_tool_start_stop(monkeypatch):
    from joha.tools.qq_web import tool as qtool

    port = _free_port()
    srv = QQWebServer(port=port)
    monkeypatch.setattr(qtool, "qq_web_server", srv)
    monkeypatch.setattr(srv_mod, "_get_adapter", lambda: None)
    monkeypatch.setattr(srv_mod, "_adapter_connected", lambda: False)
    monkeypatch.setattr(srv_mod, "_get_api", lambda: None)

    async def scenario():
        started = await qtool.execute(action="start")
        assert started.ok and f":{port}" in started.content
        status = await qtool.execute(action="status")
        assert status.ok and "运行中" in status.content
        stopped = await qtool.execute(action="stop")
        assert stopped.ok and "已停止" in stopped.content

    asyncio.run(scenario())
