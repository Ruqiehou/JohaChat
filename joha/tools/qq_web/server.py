"""QQ 消息收发页本地服务（默认 127.0.0.1:12345）。

消息收发全部经 SnowLuma（当前 OneBot 11 连接）：
- 收：订阅当前 OneBotAdapter 的群/私聊事件（Joha 已连到 SnowLuma）
- 发：经 runtime_context.get_bot_api() 调用 send_group_msg / send_private_msg
- 会话列表 / 历史：调用 SnowLuma 的 get_group_list / get_friend_list / 消息历史 API
只监听本机回环地址，不向页面暴露 token，也不自行实现 QQ 协议。
"""
from __future__ import annotations

import os
import time
import uuid
from collections import deque
from typing import Any

from aiohttp import WSMsgType, web

from joha.config.logger import tprint

PORT = 12345
MAX_CACHE = 300
PAGE_FILE = os.path.join(os.path.dirname(__file__), "page.html")


def _now() -> int:
    return int(time.time())


def _get_adapter():
    try:
        from joha.adapter.onebot_adapter import get_active_adapter

        return get_active_adapter()
    except Exception:  # noqa: BLE001 - 工具可在无适配器环境下做状态检查
        return None


def _get_api():
    try:
        from joha.runtime.runtime_context import get_bot_api

        api = get_bot_api()
        if api is not None:
            return api
    except Exception:  # noqa: BLE001
        pass
    adapter = _get_adapter()
    return getattr(adapter, "api", None) if adapter is not None else None


def _bot_uin() -> str:
    try:
        from joha.runtime.runtime_context import runtime_context

        return str(runtime_context.bot_uin or "")
    except Exception:  # noqa: BLE001
        return ""


def _backend_name() -> str:
    try:
        from joha.adapter.adapter_config import config_manager

        return str(config_manager.get_backend_name() or "snowluma")
    except Exception:  # noqa: BLE001
        return "snowluma"


def _active_instance() -> str:
    try:
        from joha.adapter.adapter_config import config_manager

        return str(config_manager.get_active_instance_name() or "")
    except Exception:  # noqa: BLE001
        return ""


def _adapter_connected() -> bool:
    adapter = _get_adapter()
    client = getattr(adapter, "client", None) if adapter is not None else None
    return bool(client is not None and getattr(client, "connected", False))


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        for key in ("list", "data", "groups", "friends", "messages"):
            nested = value.get(key)
            if isinstance(nested, list):
                return nested
    return []


def _extract_text(message: Any, raw: str = "") -> str:
    """把 OneBot 消息（字符串或消息段数组）转成可读文本。"""
    if isinstance(message, str):
        return message.strip() or raw.strip()
    if isinstance(message, list):
        parts: list[str] = []
        for seg in message:
            if not isinstance(seg, dict):
                continue
            seg_type = seg.get("type")
            data = seg.get("data") or {}
            if seg_type == "text":
                parts.append(str(data.get("text", "")))
            elif seg_type == "image":
                parts.append("[图片]")
            elif seg_type == "face":
                parts.append("[表情]")
            elif seg_type == "at":
                parts.append(f"@{data.get('qq', '')}")
            elif seg_type == "reply":
                continue
            elif seg_type == "record":
                parts.append("[语音]")
            elif seg_type == "video":
                parts.append("[视频]")
            elif seg_type == "file":
                parts.append(f"[文件:{data.get('name') or data.get('file') or ''}]")
            elif seg_type == "json":
                parts.append("[卡片]")
            elif seg_type:
                parts.append(f"[{seg_type}]")
        text = "".join(parts).strip()
        return text or raw.strip() or "[消息]"
    return str(message or raw or "").strip() or "[消息]"


def event_payload(event: Any, kind: str) -> dict[str, Any]:
    """把 OneBot 事件转成页面使用的消息结构。"""
    message = getattr(event, "message", None)
    text = getattr(message, "plain_text", "") if message is not None else ""
    text = str(text or getattr(event, "raw_message", "") or "").strip() or "[消息]"
    uid = str(getattr(event, "user_id", "") or "")
    self_id = str(getattr(event, "self_id", "") or "")
    bot = _bot_uin()
    is_self = bool(uid and (uid == bot or (self_id and uid == self_id)))
    return {
        "id": str(getattr(event, "message_id", "") or f"evt-{uuid.uuid4().hex[:10]}"),
        "sender_id": uid,
        "sender_name": str(getattr(event, "user_name", "") or uid or "未知"),
        "text": text,
        "time": int(getattr(event, "time", 0) or _now()),
        "is_self": is_self,
    }


def normalize_history(data: Any, kind: str, target_id: str) -> list[dict[str, Any]]:
    """把 SnowLuma/OneBot 历史消息统一成页面消息结构。"""
    records = data.get("messages") if isinstance(data, dict) else data
    if not isinstance(records, list):
        return []
    bot = _bot_uin()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(records):
        if not isinstance(item, dict):
            continue
        sender = item.get("sender") if isinstance(item.get("sender"), dict) else {}
        uid = str(item.get("user_id") or sender.get("user_id") or "")
        name = str(
            sender.get("card") or sender.get("nickname")
            or item.get("user_name") or uid or "未知"
        )
        try:
            ts = int(float(item.get("time") or item.get("timestamp") or _now()))
        except (TypeError, ValueError):
            ts = _now()
        msg_id = str(
            item.get("message_id") or f"{kind}:{target_id}:{uid}:{ts}:{index}"
        )
        out.append({
            "id": msg_id,
            "sender_id": uid,
            "sender_name": name,
            "text": _extract_text(item.get("message"), str(item.get("raw_message") or "")),
            "time": ts,
            "is_self": bool(bot and uid == bot),
        })
    return out


def _message_key(msg: dict[str, Any]) -> str:
    return str(
        msg.get("id")
        or f"{msg.get('sender_id')}:{msg.get('time')}:{msg.get('text')}"
    )


def merge_messages(*groups: Any) -> list[dict[str, Any]]:
    """按消息 id 去重合并并排序。"""
    by_key: dict[str, dict[str, Any]] = {}
    for group in groups:
        for msg in group or []:
            if not isinstance(msg, dict):
                continue
            by_key[_message_key(msg)] = msg
    return sorted(
        by_key.values(),
        key=lambda m: (int(m.get("time") or 0), str(m.get("id") or "")),
    )


class QQWebServer:
    """本地 QQ 消息收发页服务。"""

    def __init__(self, port: int = PORT):
        self.port = int(port)
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._app: web.Application | None = None
        self._clients: set[web.WebSocketResponse] = set()
        self._messages: dict[str, deque] = {}
        self._names: dict[str, str] = {}
        self._adapter_ref: Any = None
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def status_text(self) -> str:
        if not self._running:
            return f"QQ 消息页未运行（action=start 启动，端口 {self.port}）"
        state = "已连接" if _adapter_connected() else "未连接"
        backend = _backend_name()
        return f"QQ 消息页运行中: http://127.0.0.1:{self.port}/（{backend} {state}）"

    # ── 事件订阅 ────────────────────────────────────────────────

    def _subscribe_events(self) -> None:
        adapter = _get_adapter()
        if adapter is None or adapter is self._adapter_ref:
            return
        try:
            adapter.on_group_message()(self._on_group_event)
            adapter.on_private_message()(self._on_private_event)
            self._adapter_ref = adapter
        except Exception as e:  # noqa: BLE001 - 订阅失败不阻塞页面启动
            tprint("debug", f"[QQ消息页] 订阅事件失败: {e}")

    async def _on_group_event(self, event: Any) -> None:
        if not self._running:
            return
        gid = str(getattr(event, "group_id", "") or "")
        if not gid:
            return
        cid = f"group:{gid}"
        payload = event_payload(event, "group")
        self._append_message(cid, payload)
        await self._broadcast({"type": "message", "conversation": cid, "message": payload})

    async def _on_private_event(self, event: Any) -> None:
        if not self._running:
            return
        uid = str(getattr(event, "user_id", "") or "")
        if not uid:
            return
        cid = f"private:{uid}"
        name = str(getattr(event, "user_name", "") or "").strip()
        if name:
            self._names[cid] = name
        payload = event_payload(event, "private")
        self._append_message(cid, payload)
        await self._broadcast({"type": "message", "conversation": cid, "message": payload})

    def _append_message(self, cid: str, msg: dict[str, Any]) -> bool:
        bucket = self._messages.setdefault(cid, deque(maxlen=MAX_CACHE))
        msg_id = str(msg.get("id") or "")
        if msg_id and any(str(m.get("id") or "") == msg_id for m in bucket):
            return False
        bucket.append(msg)
        return True

    async def _broadcast(self, data: dict[str, Any]) -> None:
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send_json(data)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)

    async def _call_api(self, api: Any, action: str, params: dict[str, Any]) -> Any:
        try:
            return await api.call(action, params)
        except Exception as e:  # noqa: BLE001 - 接口不支持/临时失败时降级
            tprint("debug", f"[QQ消息页] API {action} 失败: {e}")
            return None

    # ── HTTP 处理 ──────────────────────────────────────────────

    async def _index(self, request: web.Request) -> web.StreamResponse:
        try:
            with open(PAGE_FILE, encoding="utf-8") as f:
                html = f.read()
        except Exception as e:  # noqa: BLE001
            return web.Response(status=500, text=f"page.html 读取失败: {e}")
        return web.Response(text=html, content_type="text/html", charset="utf-8")

    async def _status(self, request: web.Request) -> web.Response:
        return web.json_response({
            "ok": True,
            "running": self._running,
            "backend": _backend_name(),
            "instance": _active_instance(),
            "connected": _adapter_connected(),
            "bot_uin": _bot_uin(),
            "url": f"http://127.0.0.1:{self.port}/",
        })

    async def _conversations(self, request: web.Request) -> web.Response:
        conversations: dict[str, dict[str, Any]] = {}
        for cid, name in self._names.items():
            kind, _, target = cid.partition(":")
            conversations[cid] = {
                "id": cid, "type": kind, "target_id": target,
                "name": name or target,
            }

        api = _get_api()
        if api is not None:
            groups = await self._call_api(api, "get_group_list", {})
            for item in _as_list(groups):
                if not isinstance(item, dict):
                    continue
                gid = str(item.get("group_id") or item.get("group") or "")
                if not gid:
                    continue
                name = str(item.get("group_name") or item.get("name") or f"群 {gid}")
                cid = f"group:{gid}"
                self._names[cid] = name
                conversations[cid] = {
                    "id": cid, "type": "group", "target_id": gid, "name": name,
                }

            friends = await self._call_api(api, "get_friend_list", {})
            for item in _as_list(friends):
                if not isinstance(item, dict):
                    continue
                uid = str(item.get("user_id") or item.get("uin") or "")
                if not uid:
                    continue
                name = str(
                    item.get("remark") or item.get("nickname")
                    or item.get("name") or f"QQ {uid}"
                )
                cid = f"private:{uid}"
                self._names[cid] = name
                conversations[cid] = {
                    "id": cid, "type": "private", "target_id": uid, "name": name,
                }

        return web.json_response({
            "ok": True,
            "connected": api is not None,
            "conversations": list(conversations.values()),
        })

    async def _history(self, request: web.Request) -> web.Response:
        cid = str(request.query.get("conversation") or "")
        try:
            limit = max(1, min(200, int(request.query.get("limit", 50))))
        except (TypeError, ValueError):
            limit = 50
        kind, _, target = cid.partition(":")
        if kind not in ("group", "private") or not target.isdigit():
            return web.json_response(
                {"ok": False, "error": "conversation 参数无效"}, status=400,
            )

        api = _get_api()
        remote: list[dict[str, Any]] = []
        source = "cache"
        error = ""
        if api is not None:
            data = None
            if kind == "group":
                data = await self._call_api(
                    api, "get_group_msg_history",
                    {"group_id": int(target), "count": limit},
                )
            else:
                data = await self._call_api(
                    api, "get_friend_msg_history",
                    {"user_id": int(target), "count": limit},
                )
                if data is None:
                    data = await self._call_api(
                        api, "get_private_msg_history",
                        {"user_id": int(target), "count": limit},
                    )
            if data is not None:
                remote = normalize_history(data, kind, target)
                source = "snowluma"
            else:
                error = "SnowLuma 历史接口暂不可用，仅显示已收到的消息"

        cached = list(self._messages.get(cid, []))
        merged = merge_messages(cached, remote)[-limit:]
        if merged:
            self._messages[cid] = deque(merged[-MAX_CACHE:], maxlen=MAX_CACHE)
        return web.json_response({
            "ok": True,
            "conversation": cid,
            "messages": merged,
            "source": source,
            "error": error,
        })

    async def _send(self, request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return web.json_response({"ok": False, "error": "请求 JSON 无效"}, status=400)

        cid = str(body.get("conversation") or "")
        text = str(body.get("text") or "").strip()
        kind, _, target = cid.partition(":")
        if kind not in ("group", "private") or not target.isdigit():
            return web.json_response(
                {"ok": False, "error": "conversation 参数无效"}, status=400,
            )
        if not text:
            return web.json_response({"ok": False, "error": "消息不能为空"}, status=400)
        if len(text) > 4000:
            return web.json_response(
                {"ok": False, "error": "消息过长（最多 4000 字）"}, status=400,
            )

        api = _get_api()
        if api is None:
            return web.json_response(
                {"ok": False, "error": "SnowLuma 未连接，无法发送"}, status=503,
            )
        try:
            if kind == "group":
                data = await api.send_group_message(int(target), text)
            else:
                data = await api.send_private_message(int(target), text)
        except Exception as e:  # noqa: BLE001
            return web.json_response({"ok": False, "error": f"发送失败: {e}"}, status=502)

        mid = ""
        if isinstance(data, dict):
            mid = str(data.get("message_id") or data.get("message_id") or "")
        msg = {
            "id": mid or f"sent-{uuid.uuid4().hex[:10]}",
            "sender_id": _bot_uin(),
            "sender_name": "我",
            "text": text,
            "time": _now(),
            "is_self": True,
        }
        self._append_message(cid, msg)
        await self._broadcast({"type": "message", "conversation": cid, "message": msg})
        return web.json_response({"ok": True, "message": msg})

    async def _ws(self, request: web.Request) -> web.StreamResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self._clients.add(ws)
        try:
            await ws.send_json({
                "type": "hello",
                "backend": _backend_name(),
                "connected": _adapter_connected(),
            })
            async for msg in ws:
                if msg.type == WSMsgType.TEXT and msg.data == "ping":
                    await ws.send_str("pong")
                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                    break
        finally:
            self._clients.discard(ws)
        return ws

    def _build_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self._index)
        app.router.add_get("/ws", self._ws)
        app.router.add_get("/api/status", self._status)
        app.router.add_get("/api/conversations", self._conversations)
        app.router.add_get("/api/history", self._history)
        app.router.add_post("/api/send", self._send)
        return app

    # ── 生命周期 ────────────────────────────────────────────────

    async def start(self) -> str:
        if self._running:
            return self.status_text()
        app = self._build_app()
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", self.port)
        try:
            await site.start()
        except OSError as e:
            await runner.cleanup()
            return f"❌ QQ 消息页启动失败（端口 {self.port}）: {e}"
        self._app = app
        self._runner = runner
        self._site = site
        self._running = True
        self._subscribe_events()
        state = "已连接" if _adapter_connected() else "未连接"
        return (
            f"✅ QQ 消息页已启动: http://127.0.0.1:{self.port}/\n"
            f"消息来源: {_backend_name()}（{state}）；action=status 查看状态，action=stop 停止"
        )

    async def stop(self) -> str:
        if not self._running and self._runner is None:
            return "QQ 消息页未运行"
        self._running = False
        for ws in list(self._clients):
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass
        self._clients.clear()
        runner = self._runner
        self._runner = None
        self._site = None
        self._app = None
        if runner is not None:
            try:
                await runner.cleanup()
            except Exception as e:  # noqa: BLE001
                tprint("debug", f"[QQ消息页] 停止清理失败: {e}")
        return f"✅ QQ 消息页已停止（端口 {self.port}）"


qq_web_server = QQWebServer()
