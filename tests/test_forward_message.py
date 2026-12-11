"""合并转发测试：群总结长文本改用合并转发发送，失败回退。"""
import asyncio
import importlib

import pytest

from joha.runtime.runtime_context import runtime_context
from joha.tools.base import ToolResult

tool_mod = importlib.import_module("joha.tools.analysis.tool")
runtime_mod = importlib.import_module("joha.runtime.runtime_context")


class FakeAPI:
    def __init__(self, raise_exc=None):
        self.raise_exc = raise_exc
        self.sent = []

    async def send_forward_msg(self, nodes, group_id=None):
        if self.raise_exc:
            raise self.raise_exc
        self.sent.append((group_id, nodes))
        return {"status": "ok"}


@pytest.fixture(autouse=True)
def _bot_uin(monkeypatch):
    monkeypatch.setattr(runtime_context, "bot_uin", 123456, raising=False)


def test_long_body_is_chunked_into_multiple_nodes(monkeypatch):
    api = FakeAPI()
    monkeypatch.setattr(runtime_mod, "get_bot_api", lambda: api)
    body = "\n".join(f"第{i}行" + "内容" * 60 for i in range(10))  # 每行约 120 字符

    ok = asyncio.run(tool_mod._send_forward_summary("999", "群聊总结", body))

    assert ok is True
    group_id, nodes = api.sent[0]
    assert group_id == 999
    assert len(nodes) > 2  # 标题节点 + 至少两段正文
    assert nodes[0]["data"]["name"] == "群聊总结"
    assert nodes[0]["data"]["uin"] == "123456"
    for node in nodes:
        assert node["type"] == "node"
        assert len(node["data"]["content"][0]["data"]["text"]) <= 1000


def test_short_body_single_node(monkeypatch):
    api = FakeAPI()
    monkeypatch.setattr(runtime_mod, "get_bot_api", lambda: api)

    ok = asyncio.run(tool_mod._send_forward_summary("999", "标题", "一句话总结"))

    assert ok is True
    _, nodes = api.sent[0]
    assert len(nodes) == 2
    assert nodes[1]["data"]["content"][0]["data"]["text"] == "一句话总结"


def test_blank_body_returns_false(monkeypatch):
    api = FakeAPI()
    monkeypatch.setattr(runtime_mod, "get_bot_api", lambda: api)

    assert asyncio.run(tool_mod._send_forward_summary("999", "标题", "   \n\n")) is False
    assert api.sent == []


def test_missing_api_or_group_returns_false(monkeypatch):
    monkeypatch.setattr(runtime_mod, "get_bot_api", lambda: None)
    assert asyncio.run(tool_mod._send_forward_summary("999", "标题", "正文")) is False

    api = FakeAPI()
    monkeypatch.setattr(runtime_mod, "get_bot_api", lambda: api)
    assert asyncio.run(tool_mod._send_forward_summary("", "标题", "正文")) is False


def test_forward_failure_falls_back(monkeypatch):
    api = FakeAPI(raise_exc=RuntimeError("协议端不支持 send_forward_msg"))
    monkeypatch.setattr(runtime_mod, "get_bot_api", lambda: api)

    assert asyncio.run(tool_mod._send_forward_summary("999", "标题", "正文")) is False


def test_execute_group_summary_uses_forward(monkeypatch):
    api = FakeAPI()
    monkeypatch.setattr(runtime_mod, "get_bot_api", lambda: api)
    monkeypatch.setattr(
        tool_mod, "run_group_summary",
        lambda args="", group_id=None, limit=None: ToolResult(
            True, "群聊总结\n━━━━━━━━━━━━━━\n大家在聊分句和转发",
        ),
    )

    result = asyncio.run(tool_mod.execute_group_summary(group_id="999"))

    assert result.ok is True
    assert result.content.startswith("📨")
    assert api.sent


def test_execute_group_summary_keeps_result_when_forward_fails(monkeypatch):
    api = FakeAPI(raise_exc=RuntimeError("boom"))
    monkeypatch.setattr(runtime_mod, "get_bot_api", lambda: api)
    monkeypatch.setattr(
        tool_mod, "run_group_summary",
        lambda args="", group_id=None, limit=None: ToolResult(True, "标题\n━━━━━━━━━━━━━━\n正文"),
    )

    result = asyncio.run(tool_mod.execute_group_summary(group_id="999"))

    assert result.ok is True
    assert "正文" in result.content
