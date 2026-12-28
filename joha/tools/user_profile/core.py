"""群友档案查询核心逻辑（只读，无副作用）。

数据统一来自标准档案 ``joha.managers.user_dossier.build_dossier()``：
用户画像 + 用户级长期记忆 + 聊天风格摘要。
"""
from __future__ import annotations

import json
from typing import Any

from joha.tools.base import ToolResult

MAX_LIST = 10

_ACTIVITY_CN = {
    "very_active": "非常活跃",
    "active": "活跃",
    "moderate": "中等",
    "low": "低频",
    "inactive": "不活跃",
}


def _manager():
    from joha.managers import user_profile as up_mod

    return up_mod.user_profile_manager


def _fmt_member_list(rows: list[dict[str, Any]], group_id: str | None) -> str:
    scope = "本群" if group_id else "已建档"
    header = f"📋 {scope}群友档案（按消息数排序，共 {len(rows)} 人）"
    lines = [header, "━━━━━━━━━━━━━━"]
    for i, row in enumerate(rows, 1):
        name = row["nickname"] or "未知昵称"
        activity = _ACTIVITY_CN.get(row["activity_level"], row["activity_level"])
        lines.append(
            f"{i}. {name}（QQ {row['user_id']}）- {row['total_messages']} 条 · {activity}"
        )
    lines.append("━━━━━━━━━━━━━━")
    lines.append("💡 可再用 QQ 号或昵称查询某人的详细档案")
    return "\n".join(lines)


def _dossier_result(dossier: dict[str, Any], output_format: str) -> ToolResult:
    from joha.managers.user_dossier import format_dossier_text

    if (output_format or "").strip().lower() == "json":
        return ToolResult(True, json.dumps(dossier, ensure_ascii=False, indent=2))
    return ToolResult(True, format_dossier_text(dossier))


def run_user_profile(query: str = "", group_id: str | None = None,
                     user_id: str | None = None,
                     format: str = "text") -> ToolResult:
    """按 QQ 号/昵称查群友档案；query 为空时列出本群活跃群友。"""
    from joha.managers.user_dossier import build_dossier, has_dossier_data

    mgr = _manager()
    q = (query or "").strip()

    if not q:
        rows = mgr.list_users(group_id=group_id, limit=MAX_LIST)
        if not rows:
            return ToolResult(True, "还没有群友档案，聊得多了会自动积累。")
        return ToolResult(True, _fmt_member_list(rows, group_id))

    matched = mgr.search_users(q, group_id=group_id, limit=5)
    if not matched:
        # 只学有聊天风格/长期记忆、还没进画像的 QQ：按 QQ 号直接构建档案
        if q.isdigit():
            dossier = build_dossier(q)
            if has_dossier_data(dossier):
                return _dossier_result(dossier, format)
        return ToolResult(
            True,
            f"没找到匹配「{q}」的群友档案（可能对方发言很少，或还没记录到昵称）。",
        )

    # QQ 号精确命中直接返回完整档案
    if q.isdigit():
        for profile in matched:
            if str(profile.user_id) == q:
                return _dossier_result(build_dossier(str(profile.user_id)), format)

    if len(matched) == 1:
        return _dossier_result(build_dossier(str(matched[0].user_id)), format)

    lines = [f"找到 {len(matched)} 位匹配「{q}」的群友，请用 QQ 号或更精确的昵称再查："]
    for profile in matched:
        lines.append(
            f"- {profile.nickname or '未知昵称'}（QQ {profile.user_id}，"
            f"{profile.total_messages} 条消息）"
        )
    return ToolResult(True, "\n".join(lines))
