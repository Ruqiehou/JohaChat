"""帮助工具 —— 注册与路由层（逻辑见 core.py）"""
from __future__ import annotations

from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.help.core import run_help

TOOL_META = {
    "name": "help",
    "description": (
        "查看帮助：section=公共 查看公共命令，section=管理 查看管理命令（仅管理员），"
        "section=工具 查看已启用工具；留空显示帮助目录。"
    ),
    "category": "system",
    "aliases": ["帮助", "帮助详情", "h"],
    "parameters": {
        "type": "object",
        "properties": {
            "section": {
                "type": "string",
                "description": "帮助分类：公共 / 管理 / 工具；留空显示目录",
                "default": "",
            },
        },
        "additionalProperties": False,
    },
}


def execute(section: str = "", args: str = "", user_id: str = None,
            **_kw) -> ToolResult:
    """命令路径的文本参数走 args，模型路径的结构化参数走 section。"""
    sec = (section or "").strip() or (args or "").strip()
    try:
        from joha.commands.commands import is_admin

        admin = bool(user_id and is_admin(str(user_id)))
    except Exception:  # noqa: BLE001 - 管理员判断失败按非管理员处理
        admin = False
    return run_help(sec, is_admin=admin)


help_tool = Tool(
    name=TOOL_META["name"],
    description=TOOL_META["description"],
    parameters=TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(),
    category=TOOL_META["category"],
    aliases=TOOL_META["aliases"],
)

TOOLS = [help_tool]
TOOL_META = TOOL_META
