"""
私聊通道 —— 白名单用户与 AI 层大脑（AIBot）的独立多轮对话

- 管理员：免白名单，可执行命令（含全部 admin 指令）
- 白名单外：静默忽略（不回复、不建会话）
- 白名单内：全量工具，会话键 `private:<uid>`，与群聊上下文完全隔离
- `/重置`：清空当前用户的会话历史
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from joha.ai.bot import get_ai_bot
from joha.commands import command_handler, is_admin, normalize_fallback_command
from joha.config.logger import tprint
from joha.config.paths import PRIVATE_CHAT_FILE
from joha.messaging.splitter import sentence_splitter

WHITELIST_FILE = PRIVATE_CHAT_FILE
RESET_COMMANDS = {"/重置", "/清除", "/新会话", "/reset"}


async def _set_typing(api, user_id: int, enabled: bool) -> None:
    """设置"正在输入"状态；协议端不支持时静默跳过。"""
    try:
        await api.set_input_status(int(user_id), 1 if enabled else 0)
    except Exception as e:  # noqa: BLE001 - 状态类接口失败不影响发送
        tprint("debug", f"[私聊] 输入状态设置失败: {e}")


class PrivateChatService:
    """白名单私聊服务"""

    def __init__(self, whitelist_file: str = WHITELIST_FILE):
        self.whitelist_file = whitelist_file
        self._mtime: float = 0.0
        self._enabled: bool = False
        self._users: set[str] = set()
        self._reload()

    # ==================== 白名单 ====================

    def _reload(self) -> None:
        """按 mtime 热加载白名单，改文件即生效"""
        try:
            mtime = os.path.getmtime(self.whitelist_file)
        except OSError:
            self._enabled = False
            self._users = set()
            return
        if mtime <= self._mtime:
            return
        try:
            with open(self.whitelist_file, encoding="utf-8") as f:
                data = json.load(f)
            self._enabled = bool(data.get("enabled", True))
            self._users = {str(uid) for uid in data.get("users", [])}
            self._mtime = mtime
        except Exception as e:  # noqa: BLE001 - 白名单异常不应影响主链路
            tprint("error", f"[私聊] 白名单读取失败: {e}")

    def is_allowed(self, user_id: Any) -> bool:
        self._reload()
        return self._enabled and str(user_id) in self._users

    # ==================== 消息处理 ====================

    async def handle(self, event, api) -> None:
        """处理一条私聊消息"""
        user_id = str(event.user_id)
        is_admin_user = is_admin(user_id)
        allowed = self.is_allowed(user_id)
        # 管理员免白名单（可发指令）；其余用户必须在白名单内
        if not is_admin_user and not allowed:
            return

        # 私聊也能补充昵称，让群里/档案里认得出这个人
        try:
            from joha.managers.user_profile import user_profile_manager
            user_profile_manager.observe(user_id, nickname=getattr(event, "user_name", ""))
        except Exception:  # noqa: BLE001 - 档案记录失败不影响私聊
            pass

        text = (event.message.plain_text or "").strip()
        if not text:
            return

        # 指令优先：命中注册表则直接执行（admin 指令由注册表校验权限）
        if await self._try_command(text, user_id, event, api):
            return

        # 白名单外（仅管理员）不参与 AI 对话
        if not allowed:
            return

        session_key = f"private:{user_id}"
        bot = get_ai_bot()

        if text in RESET_COMMANDS:
            bot.clear_history(session_key=session_key)
            await api.send_private_message(user_id=event.user_id, message="已开启新会话")
            return

        try:
            tprint("info", f"[私聊] 用户{user_id}: {text[:60]}")
            await _set_typing(api, event.user_id, True)
            try:
                reply = await bot.chat(text, session_key=session_key, user_id=user_id)
                # 智能分句：拆成多条依次发送，模拟真人连发
                segments = await sentence_splitter.split(reply)
                for i, seg in enumerate(segments):
                    if i:
                        await asyncio.sleep(sentence_splitter.delay_for(seg))
                    await api.send_private_message(user_id=event.user_id, message=seg)
            finally:
                await _set_typing(api, event.user_id, False)
            tprint("info", f"[私聊] 回复: {reply[:60]}")
        except Exception as e:  # noqa: BLE001 - 私聊异常不影响群聊
            tprint("error", f"[私聊] 处理失败: {e}", exc_info=True)
            await api.send_private_message(
                user_id=event.user_id,
                message="这边出了点问题，稍后再试试",
            )

    @staticmethod
    async def _try_command(text: str, user_id: str, event, api) -> bool:
        """尝试把私聊文本当命令执行；返回 True 表示已处理"""
        from joha.commands.command_registry import get_command_registry
        from joha.runtime.tool_registry import get_tool_registry

        normalized = normalize_fallback_command(text)
        if not normalized:
            return False
        registry = get_command_registry()
        parts = normalized.split(maxsplit=1)
        cmd = parts[0].lower()
        try:
            if registry.has(cmd):
                await command_handler.handle_command(
                    normalized, user_id, None, api,
                    reply_message_id=event.message_id,
                    private_user_id=event.user_id,
                )
            else:
                if not text.startswith("/"):
                    return False
                result = await get_tool_registry().dispatch(
                    cmd, parts[1] if len(parts) > 1 else "", user_id=user_id,
                )
                if result is None:
                    return False
                if result:
                    await registry.reply(api, result, private_user_id=event.user_id)
        except Exception as e:  # noqa: BLE001 - 命令异常不应中断私聊链路
            tprint("error", f"[私聊] 命令 {cmd} 执行失败: {e}", exc_info=True)
            await api.send_private_message(
                user_id=event.user_id, message=f"❌ 命令执行失败: {e}",
            )
        return True


private_chat = PrivateChatService()
