"""
过期消息队列处理器
负责定时扫描过期的合并消息队列，并把批次分发到各群专属的处理队列
（由 MessageQueueManager 的按群 worker 串行消费），不直接跨群并发处理
"""
import asyncio

from joha.decision.group_state import group_state_manager
from joha.engine.service import message_engine
from joha.messaging.message_queue import message_queue_manager
from joha.messaging.splitter import sentence_splitter
from joha.utils.terminal import terminal


async def _get_poll_interval() -> float:
    """从配置读取轮询间隔（秒），默认 10 秒"""
    try:
        from joha.config.config_manager import config
        mq_config = config.get('message_queue', {})
        return float(mq_config.get('poll_interval_seconds', 10.0))
    except Exception:
        return 10.0


async def start_expired_queue_processor(bot_api):
    """
    启动过期队列处理循环

    Args:
        bot_api: Bot API 对象，用于发送群消息
    """
    async def _handle_one(merged_msg):
        group_id = str(merged_msg.group_id)
        try:
            responses = await asyncio.wait_for(
                message_engine.process_messages(
                    userid=merged_msg.user_id,
                    messages=merged_msg.messages,
                    group_id=group_id,
                    is_at_bot=merged_msg.is_at_bot,
                    reply_to_bot=merged_msg.reply_to_bot,
                    is_pure_sticker_or_image=merged_msg.is_pure_sticker_or_image,
                    images=merged_msg.images,
                    merged_text=merged_msg.merged_text,
                    users=merged_msg.users,
                    message_authors=merged_msg.message_authors,
                    raise_on_failure=True,
                ),
                timeout=60.0,
            )
            for response in responses:
                segments = await sentence_splitter.split(response)
                for i, seg in enumerate(segments):
                    if i:
                        await asyncio.sleep(sentence_splitter.delay_for(seg))
                    await bot_api.send_group_message(group_id=int(group_id), message=seg)
                    terminal.bot_reply(group_id, seg[:100] + ('...' if len(seg) > 100 else ''))
                group_state_manager.record_bot_reply(group_id=group_id, text=response)
        except TimeoutError:
            await message_queue_manager.requeue_failed(merged_msg)
            terminal.warning(f"群{group_id} 消息处理超时，已重新入队", "定时任务")
        except Exception as e:
            await message_queue_manager.requeue_failed(merged_msg)
            terminal.error(f"群{group_id} 消息处理失败并已重新入队: {e}", "定时任务")

    while True:
        try:
            poll_interval = await _get_poll_interval()
            await asyncio.sleep(poll_interval)
            expired_messages = await message_queue_manager.process_expired()
            # 只负责分发：每个群的处理队列由自己的 worker 串行消费
            for merged in expired_messages:
                message_queue_manager.submit_batch(merged, _handle_one)
            if expired_messages:
                terminal.info(
                    f"分发了 {len(expired_messages)} 个过期消息批次到各群队列", "定时任务",
                )
        except Exception as e:
            terminal.error(f"处理过期队列失败: {e}", "定时任务")
