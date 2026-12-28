"""
用户命令 — 所有人可用
"""
from __future__ import annotations

from joha.commands.command_registry import get_command_registry

_registry = get_command_registry()


@_registry.register("/群状态", group_scoped=True, description="查看当前群决策状态", category="general")
async def cmd_group_state(userid: str, group_id: int, bot_api, reply_message_id: int, **kwargs):
    from joha.decision.activity import activity_controller
    from joha.decision.cooldown import cooldown_manager
    from joha.decision.group_state import group_state_manager
    gid = str(group_id)
    state = group_state_manager.get(gid)
    cd_stats = cooldown_manager.get_group_stats(gid)
    try:
        activity_line = activity_controller.brief(gid) + "\n"
    except Exception:  # noqa: BLE001 - 活跃度不可用时不阻断状态输出
        activity_line = ""
    return (
        f"📊 群 {group_id} 状态\n"
        f"━━━━━━━━━━━━━━\n"
        f"消息频率: {state.msg_per_minute:.1f} 条/分钟\n"
        f"5分钟均频: {state.msg_per_5min:.1f} 条/分钟\n"
        f"总消息数: {state.total_messages}\n"
        f"机器人回复: {state.bot_replies}\n"
        f"活跃对话: {'是' if state.is_active_conversation else '否'}\n"
        f"{activity_line}"
        f"距上次回复: {cd_stats['last_reply_seconds_ago']:.0f}秒\n"
        f"群回复数: {cd_stats['total_replies']}\n"
        f"━━━━━━━━━━━━━━"
    )


def _resolve_profile_target(user_profile_manager, query: str, group_id=None):
    """解析画像目标：QQ 号直接返回；否则按昵称/昵称关键字查本群已建档用户。

    返回 (user_id, error_message)；解析成功时 error 为 None。
    """
    q = str(query or "").strip().lstrip("@").strip()
    if not q:
        return None, None
    if q.isdigit():
        return q, None

    gid = str(group_id) if group_id else None
    matches = user_profile_manager.search_users(q, group_id=gid, limit=5)
    if not matches:
        return None, f"没找到匹配「{q}」的群友档案，可以用 QQ 号、昵称或 @ 指定。"

    exact = [p for p in matches if (p.nickname or "").strip().lower() == q.lower()]
    if len(exact) == 1:
        return str(exact[0].user_id), None
    if len(matches) == 1:
        return str(matches[0].user_id), None

    lines = [f"找到 {len(matches)} 位匹配「{q}」的群友，请用 QQ 号或 @ 指定："]
    for profile in matches:
        lines.append(f"- {profile.nickname or '未知昵称'}（QQ {profile.user_id}）")
    return None, "\n".join(lines)


@_registry.register("/画像", aliases=["/风格"],
                    description="查看用户画像（含聊天风格；支持 QQ号/昵称/@；加 json 输出标准档案 JSON）",
                    category="general")
async def cmd_profile(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.managers.user_dossier import (
        build_dossier,
        dossier_to_json,
        format_dossier_text,
        has_dossier_data,
    )
    from joha.managers.user_profile import user_profile_manager

    raw_args = [a for a in (args or [])[1:] if str(a).strip()]
    want_json = bool(raw_args) and raw_args[-1].lower() == "json"
    target_args = [a for a in raw_args if a.lower() != "json"]

    at_ids = [str(a) for a in (kwargs.get("at_user_ids") or []) if str(a).isdigit()]
    lookup_error = None
    if at_ids:
        target_user = at_ids[0]
    elif target_args:
        target_user, lookup_error = _resolve_profile_target(
            user_profile_manager, " ".join(target_args), group_id,
        )
    else:
        target_user = str(userid)

    if lookup_error:
        return lookup_error
    is_self = (target_user == str(userid))

    if want_json:
        return dossier_to_json(target_user)

    dossier = build_dossier(target_user)
    if not has_dossier_data(dossier):
        if is_self:
            return "你还没有画像数据，多聊聊天就有了~"
        return f"用户 {target_user} 还没有画像数据"
    return format_dossier_text(dossier)


@_registry.register("/群档案", group_scoped=True,
                    description="查看本群档案（/群档案 json 输出标准群档案 JSON）",
                    category="general")
async def cmd_group_dossier(userid: str, group_id: int, bot_api, reply_message_id: int,
                           args: list, **kwargs):
    from joha.managers.group_dossier import (
        build_group_dossier,
        format_group_dossier_text,
        group_dossier_to_json,
        has_group_dossier_data,
    )

    raw_args = [a for a in (args or [])[1:] if str(a).strip()]
    want_json = bool(raw_args) and raw_args[-1].lower() == "json"
    gid = str(group_id)

    if want_json:
        return group_dossier_to_json(gid)

    dossier = build_group_dossier(gid)
    if not has_group_dossier_data(dossier):
        return f"群 {gid} 还没有档案数据，多聊聊天就有了~"
    return format_group_dossier_text(dossier)


@_registry.register("/活跃榜", description="查看活跃用户排行榜", category="general")
async def cmd_leaderboard(userid: str, group_id: int, bot_api, reply_message_id: int, **kwargs):
    from joha.managers.user_profile import user_profile_manager

    top_users = user_profile_manager.get_top_users(limit=10)
    if not top_users:
        return "📊 暂无用户数据"

    activity_map = {
        "very_active": "🔥", "active": "⭐",
        "moderate": "📘", "low": "💤", "inactive": "❌"
    }
    lines = ["📊 活跃用户榜 TOP10", "━━━━━━━━━━━━━━"]
    for i, user in enumerate(top_users, 1):
        icon = activity_map.get(user["activity_level"], "")
        nickname = user["nickname"] or user["user_id"][-4:]
        lines.append(f"{i}. {icon} {nickname} - {user['total_messages']}条消息")
    lines.append("━━━━━━━━━━━━━━")
    lines.append("💡 使用 /画像 QQ号 查看详细画像")
    return "\n".join(lines)

