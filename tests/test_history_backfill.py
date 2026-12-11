"""冷启动历史回填测试：首见群时补齐本地对话流。"""
import asyncio
import importlib

import pytest

# joha.engine 包把实例化后的 message_handler 导出了，需按模块名取回模块本身
mh = importlib.import_module("joha.engine.message_handler")


class FakeAPI:
    def __init__(self, payload=None, raise_exc=None):
        self.payload = payload
        self.raise_exc = raise_exc
        self.calls = []

    async def get_group_message_history(self, group_id, count=20):
        self.calls.append((group_id, count))
        if self.raise_exc:
            raise self.raise_exc
        return self.payload


class FakeConversation:
    def __init__(self, existing=None):
        self.existing = existing or []
        self.added = []

    def get_recent_messages(self, group_id, limit=30):
        return self.existing[:limit]

    def add_user_message(self, group_id, user_id, message):
        self.added.append((group_id, user_id, message))


@pytest.fixture(autouse=True)
def _clear_backfilled():
    mh._backfilled_groups.clear()
    yield
    mh._backfilled_groups.clear()


def test_backfill_adds_text_and_skips_bot(monkeypatch):
    conv = FakeConversation()
    monkeypatch.setattr("joha.managers.group_conversation.group_conversation", conv)
    monkeypatch.setattr(mh.runtime_context, "bot_uin", 999, raising=False)
    api = FakeAPI({"messages": [
        {"user_id": 111, "raw_message": "在吗"},
        {"user_id": 999, "raw_message": "我在"},
        {"sender": {"user_id": 222}, "message": [
            {"type": "text", "data": {"text": "今晚"}},
            {"type": "image", "data": {}},
        ]},
        {"user_id": 333, "message": "   "},
    ]})

    asyncio.run(mh._backfill_group_history(api, "12345"))

    assert api.calls == [(12345, 20)]
    assert conv.added == [("12345", "111", "在吗"), ("12345", "222", "今晚")]


def test_backfill_skipped_when_local_history_exists(monkeypatch):
    conv = FakeConversation(existing=[{"role": "user", "message": "已有"}])
    monkeypatch.setattr("joha.managers.group_conversation.group_conversation", conv)
    api = FakeAPI({"messages": []})

    asyncio.run(mh._backfill_group_history(api, "12345"))

    assert api.calls == []
    assert conv.added == []


def test_backfill_runs_once_per_group(monkeypatch):
    conv = FakeConversation()
    monkeypatch.setattr("joha.managers.group_conversation.group_conversation", conv)
    monkeypatch.setattr(mh.runtime_context, "bot_uin", 999, raising=False)
    api = FakeAPI({"messages": [{"user_id": 111, "raw_message": "hi"}]})

    asyncio.run(mh._backfill_group_history(api, "12345"))
    asyncio.run(mh._backfill_group_history(api, "12345"))

    assert len(api.calls) == 1


def test_backfill_swallows_api_errors(monkeypatch):
    conv = FakeConversation()
    monkeypatch.setattr("joha.managers.group_conversation.group_conversation", conv)
    api = FakeAPI(raise_exc=RuntimeError("协议端不支持"))

    asyncio.run(mh._backfill_group_history(api, "12345"))

    assert conv.added == []


def test_history_text_prefers_raw_message():
    assert mh._history_text({"raw_message": "原文", "message": []}) == "原文"
    assert mh._history_text({"message": [
        {"type": "text", "data": {"text": "拼"}},
        {"type": "text", "data": {"text": "起来"}},
    ]}) == "拼起来"
