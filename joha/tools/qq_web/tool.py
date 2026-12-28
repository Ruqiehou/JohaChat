"""QQ 消息收发页工具 —— 注册与路由层（逻辑见 server.py）"""
from __future__ import annotations

from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.qq_web.server import qq_web_server

TOOL_META = {
    "name": "qq_web",
    "description": (
        "启动本地 QQ 消息模拟收发页（127.0.0.1:12345）：消息收发全部经 SnowLuma"
        "（当前 OneBot 连接），支持查看会话/群/好友、拉取历史、发送消息。"
        "action=start 启动，action=status 查看状态，action=stop 停止。"
    ),
    "category": "web",
    "aliases": ["消息页", "收发页", "qqpage", "webchat"],
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["start", "status", "stop"],
                "description": "操作：start 启动（默认）、status 查看、stop 停止",
                "default": "start",
            },
        },
        "additionalProperties": False,
    },
}


async def execute(action: str = "start", args: str = "", **_kw) -> ToolResult:
    act = (action or "").strip().lower() or (args or "").strip().lower() or "start"
    if act in ("start", "open", "on", "启动", "打开", "开"):
        return ToolResult(True, await qq_web_server.start())
    if act in ("stop", "close", "off", "停止", "关闭", "停"):
        return ToolResult(True, await qq_web_server.stop())
    if act in ("status", "state", "状态"):
        return ToolResult(True, qq_web_server.status_text())
    return ToolResult(False, "用法: action=start|status|stop")


qq_web_tool = Tool(
    name=TOOL_META["name"],
    description=TOOL_META["description"],
    parameters=TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(
        admin_only=True,
        network_access=True,
        side_effect=True,
    ),
    category=TOOL_META["category"],
    aliases=TOOL_META["aliases"],
)

TOOLS = [qq_web_tool]
TOOL_META = TOOL_META
