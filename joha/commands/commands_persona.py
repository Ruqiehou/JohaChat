"""
人设管理命令 — 管理员权限
"""
from __future__ import annotations

from joha.commands.command_registry import get_command_registry

_registry = get_command_registry()

_UNBIND_WORDS = {"解绑", "取消", "取消绑定", "unbind", "off", "none"}


def _args_text(args, start: int = 1) -> str:
    """把命令参数从 start 开始拼成文本，支持带空格的显示名。"""
    return " ".join(
        str(a).strip() for a in (args or [])[start:] if str(a).strip()
    )


def _display_of(persona_manager, persona_id: str) -> str:
    resolved = persona_manager.resolve_persona_name(persona_id)
    if not resolved:
        return "⚠ 未知人设"
    try:
        persona = persona_manager.get_persona(resolved)
        return persona.get("display_name") or resolved
    except Exception:  # noqa: BLE001 - 查询失败时退回 id
        return resolved


@_registry.register("/人设列表", aliases=["/personas"], admin_only=True, description="查看所有人设", category="admin")
async def cmd_persona_list(**kwargs):
    from joha.managers.persona_manager import list_personas
    return list_personas()


@_registry.register("/人设信息", aliases=["/persona"], admin_only=True,
                    description="查看人设详情（群内不填名称默认看本群生效人设）", category="admin")
async def cmd_persona_info(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.managers.persona_manager import persona_info, persona_manager

    name = _args_text(args, 1)
    if not name and group_id:
        name = persona_manager.get_group_persona_name(str(group_id))
    return persona_info(name)


@_registry.register("/切换人设", admin_only=True,
                    description="切换全局/当前实例活跃人设（支持 id 或显示名）", category="admin")
async def cmd_switch_persona(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.managers.persona_manager import persona_manager, switch_persona

    name = _args_text(args, 1)
    if not name:
        return "❌ 用法: /切换人设 名称（支持 id 或显示名）"
    resolved = persona_manager.resolve_persona_name(name)
    if not resolved or not switch_persona(resolved):
        return f"❌ 切换失败：未知人设 '{name}'，使用 /人设列表 查看可用人设"
    persona = persona_manager.get_persona(resolved)
    display = persona.get("display_name") or resolved
    instance = persona_manager.get_active_instance()
    inst_label = f"（实例: {instance}）" if instance else ""
    return f"✅ 已切换人设: {resolved}（{display}）{inst_label}"


@_registry.register("/绑定人设", admin_only=True, group_scoped=True,
                    description="绑定群到指定人设（支持 id/显示名；解绑可清除绑定）", category="admin")
async def cmd_bind_persona(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.managers.persona_manager import persona_manager, set_group_persona

    parts = [str(a).strip() for a in (args or [])[1:] if str(a).strip()]
    instance = persona_manager.get_active_instance()
    inst_label = f"（实例: {instance}）" if instance else ""

    if not parts:
        gid = str(group_id)
        bound = persona_manager.get_bindings().get(gid)
        current = persona_manager.get_group_persona_name(gid)
        state = "已绑定" if bound else "未绑定（回退当前活跃人设）"
        return f"本群({gid}) 当前人设: {current}（{_display_of(persona_manager, current)}）｜{state}{inst_label}"

    if len(parts) >= 2 and parts[0].isdigit():
        # /绑定人设 群号 人设名
        gid = parts[0]
        persona_name = " ".join(parts[1:]).strip()
    else:
        # /绑定人设 人设名
        gid = str(group_id)
        persona_name = " ".join(parts).strip()

    if persona_name.lower() in _UNBIND_WORDS:
        if not set_group_persona(gid, ""):
            return f"❌ 解除绑定失败：群 {gid}"
        fallback = persona_manager.get_group_persona_name(gid)
        return (
            f"✅ 已解除群 {gid} 的人设绑定，"
            f"当前使用: {fallback}（{_display_of(persona_manager, fallback)}）{inst_label}"
        )

    resolved = persona_manager.resolve_persona_name(persona_name)
    if not resolved or not set_group_persona(gid, resolved):
        return f"❌ 绑定失败：未知人设 '{persona_name}'，用 /人设列表 查看可用人设"
    return (
        f"✅ 群 {gid} 已绑定人设: {resolved}"
        f"（{_display_of(persona_manager, resolved)}）{inst_label}"
    )


@_registry.register("/人设绑定", aliases=["/bindings"], admin_only=True,
                    description="查看群人设绑定（默认当前实例）", category="admin")
async def cmd_persona_bindings(args: list = None, **kwargs):
    from joha.managers.persona_manager import persona_manager

    args = args or []
    instance = args[1].strip() if len(args) >= 2 else persona_manager.get_active_instance()
    bindings = (
        persona_manager.get_instance_bindings(instance)
        if instance
        else persona_manager.get_bindings()
    )
    scope = f"实例 {instance}" if instance else "全局"
    active = persona_manager.get_active_persona_name()
    active_display = _display_of(persona_manager, active)

    if not bindings:
        return (
            f"「{scope}」暂无群人设绑定"
            f"（未绑定的群使用活跃人设 {active}（{active_display}））"
        )
    lines = [f"=== 群人设绑定（{scope}）==="]
    for gid, pid in sorted(bindings.items()):
        lines.append(f"- {gid} → {pid}（{_display_of(persona_manager, pid)}）")
    lines.append(
        f"共 {len(bindings)} 个群；未绑定的群使用活跃人设 {active}（{active_display}）"
    )
    return "\n".join(lines)
