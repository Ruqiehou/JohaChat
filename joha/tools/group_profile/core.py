"""群档案工具核心：读取本群标准档案（只读）。"""
from __future__ import annotations

import json

from joha.tools.base import ToolResult


def run_group_profile(group_id: str | None = None, format: str = "text") -> ToolResult:
    from joha.managers.group_dossier import (
        build_group_dossier,
        format_group_dossier_text,
        has_group_dossier_data,
    )

    if not group_id:
        return ToolResult(False, "该工具仅限群聊使用。")

    dossier = build_group_dossier(str(group_id))
    if not has_group_dossier_data(dossier):
        return ToolResult(True, "本群还没有档案数据，多聊聊天就有了。")
    if (format or "").strip().lower() == "json":
        return ToolResult(True, json.dumps(dossier, ensure_ascii=False, indent=2))
    return ToolResult(True, format_group_dossier_text(dossier))
