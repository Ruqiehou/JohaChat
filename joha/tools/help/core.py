"""帮助内容与渲染（公共 / 管理 / 工具）。"""
from __future__ import annotations

from joha.tools.base import ToolResult

_PUBLIC_SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    ("常用", [
        ("/帮助", "查看帮助目录"),
        ("/群状态", "查看当前群决策状态"),
        ("/统计", "查看运行统计"),
        ("/自检", "检查配置与连接状态"),
    ]),
    ("用户", [
        ("/画像 [QQ号|昵称|@某人] [json]", "查看用户画像（含聊天风格、标签、长期记忆）"),
        ("/群档案 [json]", "查看本群档案（记忆/模式/人设/活跃度/成员）"),
        ("/活跃榜", "查看活跃用户排行榜"),
    ]),
    ("群聊", [
        ("/活跃度 [0-1|auto|off]", "查看自主活跃度（管理员可调整）"),
    ]),
]

_ADMIN_SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    ("模式", [
        ("/模式", "查看当前全局模式"),
        ("/模式 群号", "查看指定群的模式"),
        ("/全局启动", "全局切换到主动模式"),
        ("/全局关闭", "全局切换到被动模式"),
        ("/全局全开", "全局无判定模式（所有消息回复）"),
        ("/本群启动", "本群切换到主动模式"),
        ("/本群关闭", "本群切换到被动模式"),
        ("/本群全开", "本群无判定模式（所有消息回复）"),
        ("/活跃度 [0-1|auto|off]", "调整机器人自主活跃度"),
    ]),
    ("群记忆与画像", [
        ("/记忆 [记住|删除|清除 ...]", "查看/管理本群长期记忆"),
        ("/清除风格 [QQ号]", "清除自己或指定用户的风格数据"),
        ("/设置画像 QQ号 字段 值", "设置画像标准字段（昵称/标签/兴趣/性格/风格/拉黑/VIP）"),
    ]),
    ("权限与运维", [
        ("/管理员列表", "查看管理员"),
        ("/添加管理员 QQ号", "添加管理员"),
        ("/删除管理员 QQ号", "删除管理员"),
        ("/一键打卡", "调用打卡工具为所有群批量打卡"),
        ("/实例", "查看当前后端的可用实例"),
        ("/切换实例 名称", "切换到指定后端实例（多实例模式）"),
    ]),
    ("人设", [
        ("/人设列表", "查看所有人设"),
        ("/人设信息 [名称]", "查看人设详情；群内不填名称显示本群生效人设"),
        ("/切换人设 名称", "切换当前实例活跃人设（支持 id 或显示名）"),
        ("/绑定人设 人设名", "绑定本群人设（支持 id 或显示名）"),
        ("/绑定人设 群号 人设名", "绑定指定群人设"),
        ("/绑定人设 人设名|群号 解绑", "解除人设绑定"),
        ("/人设绑定 [实例]", "查看群人设绑定（默认当前实例）"),
    ]),
    ("模型", [
        ("/模型", "查看可用对话模型列表"),
        ("/切换模型 名称", "切换到指定对话模型"),
    ]),
]


def _render_sections(title_emoji: str, title: str,
                     sections: list[tuple[str, list[tuple[str, str]]]]) -> str:
    lines = [f"{title_emoji} {title}", "━━━━━━━━━━━━━━"]
    for section, entries in sections:
        lines.append(f"【{section}】")
        for command, desc in entries:
            lines.append(f"  {command} — {desc}")
    lines.append("━━━━━━━━━━━━━━")
    return "\n".join(lines)


def render_overview(is_admin: bool = False) -> str:
    del is_admin  # 目录对所有用户一致；详情里再做权限判断
    return (
        "📖 帮助\n"
        "━━━━━━━━━━━━━━\n"
        "发送「帮助 公共」查看公共命令\n"
        "发送「帮助 管理」查看管理命令（仅管理员）\n"
        "发送「帮助 工具」查看已启用工具\n"
        "━━━━━━━━━━━━━━"
    )


def render_public() -> str:
    return _render_sections("📖", "公共帮助", _PUBLIC_SECTIONS)


def render_admin() -> str:
    return _render_sections("🛠️", "管理帮助", _ADMIN_SECTIONS)


def render_tools() -> str:
    try:
        from joha.runtime.tool_registry import get_tool_registry

        registry = get_tool_registry()
        if not registry.get_tool_names():
            registry.auto_discover()
        tools = registry.get_all_tools()
    except Exception:  # noqa: BLE001 - 工具系统不可用时仍返回说明
        tools = {}

    lines = ["📖 工具帮助", "━━━━━━━━━━━━━━"]
    lines.append("工具可由 AI 自动调用，也可用 /工具名 或 /别名 触发：")
    for name, tool in tools.items():
        aliases = "、".join(f"/{alias}" for alias in tool.aliases if alias != name)
        alias_text = f"（别名 {aliases}）" if aliases else ""
        desc = (tool.description or "").splitlines()[0][:70]
        lines.append(f"- /{name}{alias_text}：{desc}")
    if not tools:
        lines.append("（当前没有已启用工具）")
    lines.append("━━━━━━━━━━━━━━")
    return "\n".join(lines)


def run_help(section: str = "", is_admin: bool = False) -> ToolResult:
    """按分类返回帮助；section 留空显示目录。"""
    sec = str(section or "").strip().lower()
    if not sec:
        return ToolResult(True, render_overview(is_admin))

    aliases = {
        "公共": "public", "public": "public", "公共命令": "public",
        "管理": "admin", "admin": "admin", "管理命令": "admin",
        "工具": "tools", "tool": "tools", "tools": "tools", "工具命令": "tools",
    }
    kind = aliases.get(sec)
    if kind == "public":
        return ToolResult(True, render_public())
    if kind == "admin":
        if not is_admin:
            return ToolResult(True, "管理帮助仅管理员可见；可查看「帮助 公共」或「帮助 工具」。")
        return ToolResult(True, render_admin())
    if kind == "tools":
        return ToolResult(True, render_tools())
    return ToolResult(True, f"没有这个帮助分类：{section}\n\n" + render_overview(is_admin))
