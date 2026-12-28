"""
消息处理器 —— 职责收窄为：

1. 从 GroupMessageEvent 提取文本和图片
2. 记录群组状态
3. 处理斜杠命令（系统命令 + 工具调度）
4. 提取 @/回复/纯图片等元信息
5. 加入消息队列（智能合并）
6. 队列结果交给 Pipeline 处理
7. 发送回复 + 随机表情包
"""
from __future__ import annotations

import asyncio
import os
import random
import re

from joha.commands import command_handler, is_admin, normalize_fallback_command
from joha.config.logger import tprint
from joha.config.paths import PICTURES_DIR
from joha.decision.group_state import group_state_manager
from joha.engine.service import message_engine
from joha.messaging.image_utils import extract_images_from_message
from joha.messaging.message_queue import message_queue_manager
from joha.messaging.splitter import sentence_splitter
from joha.runtime.runtime_context import runtime_context
from joha.runtime.tool_registry import get_tool_registry
from joha.utils.terminal import terminal


def _get_random_tupi() -> str | None:
    """从统一资源目录动态选择图片，支持运行时新增资源。"""
    if not os.path.isdir(PICTURES_DIR):
        return None
    images = [
        f for f in os.listdir(PICTURES_DIR)
        if f.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".webp"))
    ]
    if not images:
        return None
    return os.path.join(PICTURES_DIR, random.choice(images))


# ── 拟人化小动作 ──
# 贴表情回应：跳过回复时用小概率"贴一下"代替说话
_REACT_PROBABILITY = 0.2
_REACT_EMOJI_ID = 66  # QQ 表情编号，66 = 爱心
# 回复前随机停顿（模拟看消息/打字），单位秒
_FIRST_DELAY_MIN = 0.5
_FIRST_DELAY_MAX = 2.5
# 每次回复后附随机表情包的概率（不再每条都发）
_TUPI_PROBABILITY = 0.25
_REACT_KEYWORDS = (
    "哈哈", "笑死", "草", "牛", "666", "绝了", "好耶", "泪目",
    "破防", "绷不住", "离谱", "太强", "真的假的", "好家伙",
)

# 已做过历史回填的群（每进程每群只回填一次）
_backfilled_groups: set[str] = set()


def _should_react(text: str) -> bool:
    """只有短小、带明显情绪的消息才值得贴表情，避免噪音。"""
    compact = (text or "").strip()
    if not compact or len(compact) > 60:
        return False
    return any(keyword in compact for keyword in _REACT_KEYWORDS)


async def _set_typing(bot_api, target_id: int, enabled: bool) -> None:
    """设置"正在输入"状态；协议端不支持时静默跳过。"""
    try:
        await bot_api.set_input_status(int(target_id), 1 if enabled else 0)
    except Exception as e:  # noqa: BLE001 - 状态类接口失败不影响发送
        tprint("debug", f"[拟人] 输入状态设置失败: {e}")


async def _maybe_react(bot_api, event, text: str) -> None:
    """决定不回复时，按概率给原消息贴表情回应，代替发言。"""
    if not _should_react(text):
        return
    # 冲机器人来的消息（@/引用）却没接住，贴表情显得敷衍，跳过
    if event.at_user_ids or event.reply_message_id is not None:
        return
    try:
        from joha.engine.service import message_engine
        mode = message_engine.get_group_mode(str(event.group_id))
    except Exception as e:  # noqa: BLE001
        tprint("debug", f"[拟人] 读取群模式失败，跳过表情回应: {e}")
        return
    if mode not in ("active", "unrestricted"):
        return
    if random.random() > _REACT_PROBABILITY:
        return
    try:
        await bot_api.set_msg_emoji_like(event.message_id, _REACT_EMOJI_ID)
        tprint("debug", f"[拟人] 已给群{event.group_id} 消息{event.message_id} 贴表情")
    except Exception as e:  # noqa: BLE001
        tprint("debug", f"[拟人] 贴表情失败: {e}")


def _history_text(item: dict) -> str:
    """从一条历史消息里尽量取出可读文本。"""
    raw = str(item.get("raw_message") or "").strip()
    if raw:
        return raw
    segments = item.get("message")
    if isinstance(segments, list):
        parts = []
        for seg in segments:
            if isinstance(seg, dict) and seg.get("type") == "text":
                parts.append(str(seg.get("data", {}).get("text", "")))
        return "".join(parts).strip()
    return str(segments or "").strip()


async def _backfill_group_history(bot_api, group_id: str) -> None:
    """首次见到该群时，从协议端拉最近消息回填本地对话流，补齐冷启动上下文。"""
    from joha.managers.group_conversation import group_conversation
    from joha.runtime.runtime_context import runtime_context

    # 每个群每个进程只尝试一次，避免学习链路未落盘时反复回填
    if group_id in _backfilled_groups:
        return
    _backfilled_groups.add(group_id)

    try:
        if group_conversation.get_recent_messages(group_id, limit=1):
            return
        data = await asyncio.wait_for(
            bot_api.get_group_message_history(int(group_id), count=20),
            timeout=5.0,
        )
    except Exception as e:  # noqa: BLE001 - 回填失败不影响正常处理
        tprint("debug", f"[消息处理] 群{group_id} 历史回填跳过: {e}")
        return

    records = data.get("messages") if isinstance(data, dict) else None
    if not isinstance(records, list):
        return

    filled = 0
    for item in records:
        if not isinstance(item, dict):
            continue
        uid = item.get("user_id") or item.get("sender", {}).get("user_id")
        try:
            if not uid or int(uid) == runtime_context.bot_uin:
                continue
        except (TypeError, ValueError):
            continue
        text = _history_text(item)
        if not text:
            continue
        try:
            group_conversation.add_user_message(group_id, str(uid), text)
            filled += 1
        except Exception:  # noqa: BLE001
            return
    if filled:
        tprint("info", f"[消息处理] 群{group_id} 冷启动回填 {filled} 条历史消息")


def _should_quote_reply(text: str, is_at_bot: bool, reply_to_bot: bool, group_id: str) -> bool:
    """发群消息时是否使用「引用回复」。

    只在这条消息本来就是冲机器人来的（@、引用、命令、句首叫名字），
    或机器人刚说完、用户在说「继续」时才引用；其它情况正常发消息。
    """
    from joha.decision.reply_decision import is_addressed_to_bot, is_continuation_text

    if is_addressed_to_bot(
        text, is_at_bot=is_at_bot, reply_to_bot=reply_to_bot, group_id=group_id,
    ):
        return True
    try:
        if group_state_manager.get(group_id).last_msg_from_bot and is_continuation_text(text):
            return True
    except Exception as e:  # noqa: BLE001 - 状态缺失时按不引用处理
        tprint("debug", f"[消息处理] 判断引用失败: {e}")
    return False


class MessageHandler:
    """
    消息处理器 —— 提取 → 路由 → 队列 → Pipeline → 发送
    """

    @staticmethod
    async def process_group_message(event, bot_api):
        """处理群消息"""

        # ── 1. 提取消息内容 ──
        actual_message = event.message.plain_text
        userid = event.user_id
        group_id = str(event.group_id)
        image_urls = await extract_images_from_message(event, bot_api)
        terminal.debug(f"提取图片: 用户{userid} 群{group_id} 图片数={len(image_urls)}", "vl-llm")

        # ── 1.1 记录群友身份（群名片昵称 + 所在群），供画像与上下文认人 ──
        try:
            from joha.managers.user_profile import user_profile_manager
            user_profile_manager.observe(
                str(userid), nickname=getattr(event, "user_name", ""), group_id=group_id,
            )
        except Exception as e:  # noqa: BLE001 - 档案记录失败不影响消息处理
            tprint("debug", f"[画像] 观察用户失败: {e}")

        if not actual_message and not image_urls:
            return

        # ── 1.5 冷启动：本地无该群上下文时，从协议端回填最近消息 ──
        await _backfill_group_history(bot_api, group_id)

        # ── 2. 记录群消息到状态追踪器 ──
        terminal.group_message(group_id, event.user_name or "用户", userid, actual_message or "[图片]")
        group_state_manager.record_message(
            group_id=group_id, user_id=str(userid),
            text=actual_message or "[图片]", is_bot=False,
        )

        # ── 3. 处理斜杠命令（短路，不入队列 / Pipeline）──
        fallback_command = normalize_fallback_command(actual_message)
        if fallback_command:
            handled = await command_handler.handle_command(
                fallback_command, str(userid), event.group_id, bot_api,
                reply_message_id=event.message_id,
                at_user_ids=event.at_user_ids,
            )
            if handled is not None:
                return  # 系统命令已发送回复

            # 未处理 + 归一化为 / 命令 → 工具调度
            # 覆盖：/wordcloud，以及「词云」「群总结」等自然语言入口
            if fallback_command.startswith("/"):
                parts = fallback_command.split(" ", 1)
                cmd = parts[0].lower()
                args = parts[1].strip() if len(parts) > 1 else ""
                tool_response = await get_tool_registry().dispatch(
                    cmd, args, user_id=str(userid), images=image_urls or [],
                    group_id=str(event.group_id),
                )
                if tool_response:
                    await _send_tool_response(bot_api, event, tool_response)
                    return
                # 仅对显式 / 命令提示未知；无斜杠别名失败则静默
                if actual_message.startswith("/") and is_admin(str(userid)):
                    await bot_api.send_group_message(
                        group_id=int(event.group_id),
                        message=f"❌ 未知命令: {cmd}\n使用 /帮助 查看可用命令",
                        reply_message_id=event.message_id,
                    )
                return

        # ── 3.5 中文关键词匹配（工具别名） ──
        if actual_message and not actual_message.startswith("/"):
            text = actual_message.strip()
            tool_response = await get_tool_registry().dispatch(
                text, "", user_id=str(userid), images=image_urls or [],
                group_id=str(event.group_id),
            )
            if tool_response:
                await _send_tool_response(bot_api, event, tool_response)
                return

        # ── 4. 提取元数据 ──
        is_at_bot = (event.at_user_ids and runtime_context.bot_uin in event.at_user_ids) or False
        reply_to_bot = False
        if event.reply_message_id is not None:
            if event.reply_sender_user_id:
                reply_to_bot = event.reply_sender_user_id == runtime_context.bot_uin
            else:
                try:
                    reply_msg = await bot_api.get_message(event.reply_message_id)
                    if isinstance(reply_msg, dict):
                        sender_id = reply_msg.get("sender", {}).get("user_id", 0)
                        reply_to_bot = int(sender_id) == runtime_context.bot_uin
                except Exception as e:
                    tprint("debug", f"[消息处理] 获取被回复消息失败，按非回复机器人处理: {e}")

        is_pure_sticker_or_image = len(image_urls) > 0 and not actual_message

        # ── 5. 加入消息队列 ──
        merged_msg = await message_queue_manager.add_message(
            user_id=str(userid),
            group_id=group_id,
            message=actual_message,
            images=image_urls,
            is_at_bot=is_at_bot,
            reply_to_bot=reply_to_bot,
            is_pure_sticker_or_image=is_pure_sticker_or_image,
        )
        if not merged_msg:
            return  # 等待更多消息

        target_group_id = str(merged_msg.group_id)
        if target_group_id != group_id:
            tprint("error", f"[消息处理] 批次群号不一致，丢弃: 事件群{group_id} 批次群{target_group_id}")
            return

        # ── 6/7. 处理与发送交给该群专属队列 ──
        # 同群按批 FIFO 串行（回复不交错），不同群各自 worker 并行且互不串消息。
        # 只有「专门回这条消息」时才引用；正常插话不引用
        quote_id = None
        if _should_quote_reply(actual_message, is_at_bot, reply_to_bot, target_group_id):
            quote_id = event.message_id

        async def _send_one(response: str) -> None:
            # 先停一下再开始“正在输入”，模拟看消息和思考
            await asyncio.sleep(random.uniform(_FIRST_DELAY_MIN, _FIRST_DELAY_MAX))
            # 智能分句：一条回复拆成多条依次发送，模拟真人连发
            segments = await sentence_splitter.split(response)
            if not segments:
                return
            await _set_typing(bot_api, int(target_group_id), True)
            try:
                for i, seg in enumerate(segments):
                    if i:
                        await asyncio.sleep(sentence_splitter.delay_for(seg))
                    await bot_api.send_group_message(
                        group_id=int(target_group_id),
                        message=seg,
                        # 只对第一条引用，后续分条正常发送更自然
                        reply_message_id=quote_id if i == 0 else None,
                    )
                    terminal.bot_reply(target_group_id, seg[:100])
            finally:
                await _set_typing(bot_api, int(target_group_id), False)
            group_state_manager.record_bot_reply(group_id=target_group_id, text=response)

            # 偶尔补一张表情包，不再每条都发
            if random.random() < _TUPI_PROBABILITY:
                tupi_img = _get_random_tupi()
                if tupi_img:
                    await bot_api.send_group_message(
                        group_id=int(target_group_id), image_path=tupi_img,
                    )

        async def _process_batch(batch) -> None:
            try:
                responses = await asyncio.wait_for(
                    message_engine.process_messages(
                        userid=batch.user_id,
                        messages=batch.messages,
                        group_id=target_group_id,
                        is_at_bot=batch.is_at_bot,
                        reply_to_bot=batch.reply_to_bot,
                        is_pure_sticker_or_image=batch.is_pure_sticker_or_image,
                        images=batch.images,
                        merged_text=batch.merged_text,
                        users=batch.users,
                        message_authors=batch.message_authors,
                    ),
                    timeout=90.0,
                )
            except TimeoutError:
                tprint("warning", f"[消息处理] 超时: 群{target_group_id} 用户{batch.user_id}")
                return
            except Exception as e:
                tprint("error", f"[消息处理] 异常: {e}")
                return

            if not responses:
                # 没接话：小概率贴个表情回应，代替发言
                await _maybe_react(bot_api, event, actual_message)
                return

            results = await asyncio.gather(
                *[_send_one(r) for r in responses],
                return_exceptions=True,
            )
            for i, r in enumerate(results):
                if isinstance(r, Exception):
                    tprint("error", f"发送第{i}条回复失败: {r}")

        message_queue_manager.submit_batch(merged_msg, _process_batch)


async def _send_tool_response(bot_api, event, tool_response: str):
    """发送工具回复（可能含截图路径或文件）"""
    # 文件发送标记：📎FILE:绝对路径
    file_match = re.search(r"📎FILE:(.+)", tool_response)
    if file_match:
        file_path = file_match.group(1).strip()
        # 先发送文本部分（去掉标记行）
        text_part = tool_response.replace(file_match.group(0), "").strip()
        if text_part:
            await bot_api.send_group_message(
                group_id=int(event.group_id),
                message=text_part,
                reply_message_id=event.message_id,
            )
        # 发送文件
        from joha.adapter.transport.segment import MessageSegment
        await bot_api.send_group_message_segments(
            group_id=int(event.group_id),
            segments=[MessageSegment.file(file_path)],
            reply_message_id=event.message_id,
        )
        return

    screenshot_match = re.search(r"📁(?:\s*文件路径:)?\s*(.+\.png)", tool_response)
    if screenshot_match:
        screenshot_path = screenshot_match.group(1).strip()
        await bot_api.send_group_message(
            group_id=int(event.group_id),
            message=tool_response,
            image_path=screenshot_path,
            reply_message_id=event.message_id,
        )
    else:
        await bot_api.send_group_message(
            group_id=int(event.group_id),
            message=tool_response,
            reply_message_id=event.message_id,
        )


message_handler = MessageHandler()
