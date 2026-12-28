"""群友档案工具 —— 注册与路由层（逻辑见 core.py）"""
from __future__ import annotations

from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.user_profile.core import run_user_profile

TOOL_META = {
    "name": "user_profile",
    "description": (
        "查询群友的个人档案（只读）：昵称、活跃度、情绪、兴趣/性格标签、聊天风格、长期记忆等。"
        "query 填 QQ 号或昵称/昵称关键字；留空则列出本群活跃群友。"
        "format=json 返回标准档案 JSON（joha/schemas/user_dossier.schema.json）。"
        "想知道某个群友是谁、有什么偏好时可以调用。"
    ),
    "category": "general",
    "aliases": ["群友档案", "档案", "up", "查群友", "群友"],
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "QQ 号或昵称/昵称关键字；留空表示列出本群群友",
                "default": "",
            },
            "format": {
                "type": "string",
                "enum": ["text", "json"],
                "description": "输出格式：text 可读文本（默认），json 标准档案 JSON",
                "default": "text",
            },
        },
        "additionalProperties": False,
    },
}


def execute(query: str = "", args: str = "", group_id: str = None,
            user_id: str = None, format: str = "text", **_kw) -> ToolResult:
    """命令路径的文本参数走 args，模型路径的结构化参数走 query。"""
    q = (query or "").strip() or (args or "").strip()
    return run_user_profile(query=q, group_id=group_id, user_id=user_id, format=format)


user_profile_tool = Tool(
    name=TOOL_META["name"],
    description=TOOL_META["description"],
    parameters=TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(filesystem_read=True),
    category=TOOL_META["category"],
    aliases=TOOL_META["aliases"],
)

TOOLS = [user_profile_tool]
TOOL_META = TOOL_META
