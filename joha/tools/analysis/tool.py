"""群分析工具 — 注册与路由层（逻辑见 core.py）"""
import asyncio

from joha.config.logger import tprint
from joha.tools.base import Tool, ToolPolicy, ToolResult

from .core import run_group_summary, run_wordcloud

# 合并转发单节点文本上限，超过则拆成多个转发节点
_FORWARD_CHUNK = 800


async def _send_forward_summary(group_id: str, title: str, body: str) -> bool:
    """把群总结用合并转发发出，避免长文本刷屏。"""
    from joha.adapter.transport.segment import MessageSegment
    from joha.runtime.runtime_context import get_bot_api, runtime_context

    api = get_bot_api()
    if api is None or not group_id:
        return False

    # 按行切块，尽量保持语义完整
    chunks: list[str] = []
    buf: list[str] = []
    size = 0
    for line in (body or "").splitlines():
        if not line.strip():
            continue
        if size + len(line) > _FORWARD_CHUNK and buf:
            chunks.append("\n".join(buf))
            buf, size = [], 0
        buf.append(line)
        size += len(line) + 1
    if buf:
        chunks.append("\n".join(buf))
    if not chunks:
        return False

    uin = runtime_context.bot_uin or 0
    nodes = [MessageSegment.node(title, uin, [MessageSegment.text(title)])]
    nodes += [
        MessageSegment.node(title, uin, [MessageSegment.text(chunk)])
        for chunk in chunks
    ]
    try:
        await api.send_forward_msg(nodes, group_id=int(group_id))
        return True
    except Exception as e:  # noqa: BLE001 - 转发失败回退普通发送
        tprint("warning", f"[群总结] 合并转发失败，回退普通发送: {e}")
        return False


def execute_wordcloud(args: str = "", group_id: str = None, user_id: str = None, limit: int = None) -> ToolResult:
    """生成群词云图片（路由到 core）"""
    return run_wordcloud(args=args, group_id=group_id, limit=limit)


async def execute_group_summary(args: str = "", group_id: str = None, user_id: str = None, limit: int = None) -> ToolResult:
    """AI 生成群聊总结（路由到 core）；长文本改用合并转发发送"""
    result = await asyncio.to_thread(
        run_group_summary, args=args, group_id=group_id, limit=limit,
    )
    if not result.ok or not group_id:
        return result

    header, sep, body = result.content.partition("\n━━━━━━━━━━━━━━\n")
    title = header.strip() or "群聊总结"
    sent = await _send_forward_summary(str(group_id), title, body or result.content)
    if sent:
        return ToolResult(True, f"📨 {title} 已用合并转发发送")
    return result


wordcloud_tool = Tool(
    name="wordcloud",
    description="根据本群历史消息生成词云图片，可选参数为消息条数上限",
    parameters={
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "参与统计的最近消息条数，0 表示全部",
                "default": 0,
            }
        },
        "additionalProperties": False,
    },
    handler=execute_wordcloud,
    policy=ToolPolicy(requires_group_id=True, filesystem_write=True, ai_model_access=True),
    category="analysis",
    aliases=["wc"],
)
summary_tool = Tool(
    name="group_summary",
    description="用 AI 总结本群近期聊天话题与氛围，可选参数为消息条数上限",
    parameters={
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "参与总结的最近消息条数",
                "default": 200,
            }
        },
        "additionalProperties": False,
    },
    handler=execute_group_summary,
    policy=ToolPolicy(requires_group_id=True, filesystem_read=True, ai_model_access=True),
    category="analysis",
    aliases=["summary"],
)

# 兼容旧 TOOLS 列表与单工具约定
TOOLS = [wordcloud_tool, summary_tool]
TOOL_META = {
    "name": "wordcloud",
    "description": "根据本群历史消息生成词云图片，可选参数为消息条数上限",
    "category": "analysis",
    "aliases": ["wc"],
    "parameters": {},
}


def _legacy(fn):
    if asyncio.iscoroutinefunction(fn):
        return fn

    def _runner(*args, **kwargs):
        result = fn(*args, **kwargs)
        return result.content if isinstance(result, ToolResult) else str(result)
    return _runner


execute_wordcloud = _legacy(execute_wordcloud)
execute_group_summary = _legacy(execute_group_summary)
execute = _legacy(execute_wordcloud)
