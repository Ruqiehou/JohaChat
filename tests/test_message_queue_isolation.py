"""消息队列按群隔离与串行处理测试。"""
import asyncio

from joha.messaging.message_queue.manager import MessageQueueManager
from joha.messaging.message_queue.models import MergedMessage


def _manager() -> MessageQueueManager:
    manager = MessageQueueManager(merge_window=60.0)
    manager.enabled = True
    manager.max_queue_size = 100
    manager.llm_judge._enabled = False
    return manager


def _merged(group_id: str, text: str) -> MergedMessage:
    return MergedMessage(
        user_id="u1",
        group_id=group_id,
        messages=[text],
        merged_text=text,
        timestamp=0.0,
        last_timestamp=0.0,
    )


def test_group_queues_stay_isolated():
    async def scenario():
        manager = _manager()
        try:
            assert await manager.add_message("u1", "g1", "甲群第一句") is None
            assert await manager.add_message("u2", "g2", "乙群第一句") is None

            merged_g1 = await manager.force_process("u1", "g1")
            assert merged_g1 is not None
            assert merged_g1.group_id == "g1"
            assert merged_g1.messages == ["甲群第一句"]
            assert merged_g1.users == ["u1"]
            # 处理 g1 不影响 g2 的队列
            assert list(manager.message_queues["g2"].keys()) == ["u2"]

            merged_g2 = await manager.force_process("u2", "g2")
            assert merged_g2 is not None
            assert merged_g2.group_id == "g2"
            assert merged_g2.messages == ["乙群第一句"]
        finally:
            manager.shutdown()

    asyncio.run(scenario())


def test_submit_batch_serial_per_group_and_parallel_across_groups():
    async def scenario():
        manager = _manager()
        log: list[str] = []
        release_g1 = asyncio.Event()
        g1_first_started = asyncio.Event()

        async def g1_first(batch):
            log.append(f"start:{batch.group_id}:{batch.merged_text}")
            g1_first_started.set()
            await release_g1.wait()
            log.append(f"end:{batch.group_id}:{batch.merged_text}")

        async def g1_second(batch):
            log.append(f"start:{batch.group_id}:{batch.merged_text}")
            log.append(f"end:{batch.group_id}:{batch.merged_text}")

        async def g2(batch):
            log.append(f"start:{batch.group_id}:{batch.merged_text}")
            log.append(f"end:{batch.group_id}:{batch.merged_text}")

        try:
            manager.submit_batch(_merged("g1", "g1-1"), g1_first)
            await asyncio.wait_for(g1_first_started.wait(), timeout=1.0)
            manager.submit_batch(_merged("g1", "g1-2"), g1_second)
            manager.submit_batch(_merged("g2", "g2-1"), g2)

            # g1 第一批被卡住时，g2 应能独立跑完；g1 第二批不能抢跑
            for _ in range(100):
                if "end:g2:g2-1" in log:
                    break
                await asyncio.sleep(0.01)
            assert "end:g2:g2-1" in log
            assert "start:g1:g1-2" not in log

            release_g1.set()
            for _ in range(100):
                if "end:g1:g1-2" in log:
                    break
                await asyncio.sleep(0.01)
            assert "end:g1:g1-2" in log
            assert log.index("end:g1:g1-1") < log.index("start:g1:g1-2")
        finally:
            release_g1.set()
            manager.shutdown()

    asyncio.run(scenario())
