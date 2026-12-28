"""群档案工具 —— 注册与路由层（逻辑见 core.py）"""
from __future__ import annotations

from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.group_profile.core import run_group_profile

TOOL_META = {
    "name": "group_profile",
    "description": (
        "读取本群的标准档案（只读）：群记忆（摘要/话题/事实）、群长期记忆、群模式、"
        "绑定人设、群状态统计、自主活跃度、活跃成员与聊天记录统计。"
        "format=json 返回标准群档案 JSON（joha/schemas/group_dossier.schema.json）。"
    ),
    "category": "general",
    "aliases": ["群档案", "gp", "群资料"],
    "parameters": {
        "type": "object",
        "properties": {
            "format": {
                "type": "string",
                "enum": ["text", "json"],
                "description": "输出格式：text 可读文本（默认），json 标准群档案 JSON",
                "default": "text",
            },
        },
        "additionalProperties": False,
    },
}


def execute(format: str = "text", args: str = "", group_id: str = None, **_kw) -> ToolResult:
    """命令路径的文本参数走 args，模型路径的结构化参数走 format。"""
    fmt = (format or "").strip() or (args or "").strip() or "text"
    return run_group_profile(group_id=group_id, format=fmt)


group_profile_tool = Tool(
    name=TOOL_META["name"],
    description=TOOL_META["description"],
    parameters=TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(requires_group_id=True, filesystem_read=True),
    category=TOOL_META["category"],
    aliases=TOOL_META["aliases"],
)

TOOLS = [group_profile_tool]
TOOL_META = TOOL_META
