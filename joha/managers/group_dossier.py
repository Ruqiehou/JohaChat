"""群档案（标准 JSON）—— 整合群记忆、群长期记忆、模式、人设、状态与活跃成员。

与 ``user_dossier`` 对称，统一出口：
- ``build_group_dossier(group_id)``    构建标准群档案 dict
- ``group_dossier_to_json(group_id)``  序列化为 JSON 字符串
- ``validate_group_dossier(data)``     按 ``group_dossier.schema.json`` 校验
- ``format_group_dossier_text(dossier)`` 渲染为可读文本
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from joha.schemas.loader import validate_with_schema

GROUP_DOSSIER_SCHEMA_VERSION = 1
GROUP_DOSSIER_SCHEMA = "group_dossier.schema.json"
GROUP_MEMORY_SCHEMA = "group_memory.schema.json"

_MODE_CN = {"active": "主动", "passive": "被动", "unrestricted": "无判定"}


def validate_group_dossier(data: Any) -> list[str]:
    return validate_with_schema(data, GROUP_DOSSIER_SCHEMA)


def validate_group_memory(data: Any) -> list[str]:
    return validate_with_schema(data, GROUP_MEMORY_SCHEMA)


def _safe_mode(value: Any) -> str:
    value = str(value or "")
    return value if value in _MODE_CN else "passive"


def _persona_block(group_id: str) -> dict[str, str]:
    try:
        from joha.managers.persona_manager import persona_manager

        bound = persona_manager.get_bindings().get(str(group_id))
        persona = persona_manager.resolve_persona(group_id=str(group_id))
        name = str(persona.get("name") or "")
        display_name = str(persona.get("display_name") or name)
        return {
            "name": name,
            "display_name": display_name,
            "source": "group_binding" if bound else "global",
        }
    except Exception:  # noqa: BLE001 - 人设不可用不影响群档案
        return {"name": "", "display_name": "", "source": "global"}


def _mode_block(group_id: str) -> dict[str, str]:
    try:
        from joha.config.config_manager import config
        from joha.managers.group_mode import group_mode_config

        global_mode = _safe_mode(config.get("bot.mode", "passive"))
        modes = group_mode_config.get_all_modes()
        gid = str(group_id)
        if gid in modes:
            return {"value": _safe_mode(modes[gid]), "source": "group"}
        return {"value": global_mode, "source": "global"}
    except Exception:  # noqa: BLE001
        return {"value": "passive", "source": "global"}


def _memory_block(group_id: str) -> dict[str, Any]:
    try:
        from joha.managers.group_memory import group_memory_manager

        data = group_memory_manager._get_instance(str(group_id)).get()
    except Exception:  # noqa: BLE001 - 群记忆不可用不影响群档案
        data = {}
    return {
        "summary": str(data.get("summary", "") or ""),
        "topics": [str(t) for t in (data.get("topics") or [])][:10],
        "facts": [str(f) for f in (data.get("facts") or [])][:50],
        "updated_at": str(data.get("updated_at", "") or ""),
    }


def _long_term_items(group_id: str) -> list[dict[str, str]]:
    try:
        from joha.memory.long_term import long_term_memory

        items = long_term_memory.list_items(group_id=str(group_id), limit=50)
    except Exception:  # noqa: BLE001
        items = []
    return [
        {
            "id": str(item.get("id", "")),
            "content": str(item.get("content", "")),
            "kind": str(item.get("kind", "fact")),
            "source": str(item.get("source", "")),
            "updated_at": str(item.get("updated_at", "")),
        }
        for item in items
        if item.get("scope") == "group" and item.get("content")
    ]


def _stats_block(group_id: str) -> dict[str, Any]:
    try:
        from joha.decision.group_state import group_state_manager

        state = group_state_manager.peek(str(group_id))
    except Exception:  # noqa: BLE001
        state = None
    if state is None:
        return {
            "total_messages": 0,
            "bot_replies": 0,
            "last_active_ts": 0.0,
            "msg_per_minute": 0.0,
            "msg_per_5min": 0.0,
            "is_active_conversation": False,
            "top_topics": [],
        }
    return {
        "total_messages": int(state.total_messages),
        "bot_replies": int(state.bot_replies),
        "last_active_ts": float(state.last_active_ts),
        "msg_per_minute": round(float(state.msg_per_minute), 2),
        "msg_per_5min": round(float(state.msg_per_5min), 2),
        "is_active_conversation": bool(state.is_active_conversation),
        "top_topics": [
            {"topic": str(topic), "count": int(count)}
            for topic, count in state.get_top_topics(5)
        ],
    }


def _clamp01(value: Any) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = 0.0
    return max(0.0, min(1.0, num))


def _autonomy_block(group_id: str) -> dict[str, Any]:
    try:
        from joha.decision.activity import activity_controller

        bias = activity_controller.bias(str(group_id))
        energy, talkativeness = activity_controller.snapshot(str(group_id))
        return {
            "enabled": bool(bias.enabled),
            "energy": round(_clamp01(energy), 3),
            "talkativeness": round(_clamp01(talkativeness), 3),
            "mood": str(bias.mood or ""),
            "logit_bonus": round(float(bias.logit_bonus), 3),
            "threshold_delta": round(float(bias.threshold_delta), 3),
            "cooldown_scale": round(float(bias.cooldown_scale), 3),
        }
    except Exception:  # noqa: BLE001
        return {
            "enabled": False,
            "energy": 0.0,
            "talkativeness": 0.0,
            "mood": "",
            "logit_bonus": 0.0,
            "threshold_delta": 0.0,
            "cooldown_scale": 1.0,
        }


def _members_block(group_id: str) -> list[dict[str, Any]]:
    try:
        from joha.managers.user_profile import user_profile_manager

        rows = user_profile_manager.list_users(group_id=str(group_id), limit=10)
    except Exception:  # noqa: BLE001
        rows = []
    allowed = {"inactive", "low", "moderate", "active", "very_active"}
    members = []
    for row in rows:
        level = str(row.get("activity_level", "inactive"))
        members.append({
            "user_id": str(row.get("user_id", "")),
            "nickname": str(row.get("nickname", "") or ""),
            "total_messages": int(row.get("total_messages", 0)),
            "activity_level": level if level in allowed else "inactive",
        })
    return members


def _conversation_block(group_id: str) -> dict[str, Any]:
    try:
        from joha.managers.group_conversation import group_conversation

        records = group_conversation.get_recent_messages(str(group_id), limit=500)
    except Exception:  # noqa: BLE001
        records = []
    records = [
        r for r in (records or [])
        if isinstance(r, dict) and str(r.get("message") or "").strip()
    ]
    users = {
        str(r.get("user_id"))
        for r in records
        if r.get("role") != "assistant" and r.get("user_id")
    }
    last_at = records[-1].get("timestamp") if records else None
    return {
        "stored_messages": len(records),
        "unique_users": len(users),
        "last_message_at": str(last_at) if last_at else None,
    }


def build_group_dossier(group_id: str) -> dict[str, Any]:
    """构建某个群的标准档案 dict（只读）。"""
    gid = str(group_id)
    return {
        "schema_version": GROUP_DOSSIER_SCHEMA_VERSION,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "group_id": gid,
        "persona": _persona_block(gid),
        "mode": _mode_block(gid),
        "memory": _memory_block(gid),
        "long_term": _long_term_items(gid),
        "stats": _stats_block(gid),
        "autonomy": _autonomy_block(gid),
        "members": _members_block(gid),
        "conversation": _conversation_block(gid),
    }


def group_dossier_to_json(group_id: str, indent: int = 2) -> str:
    """构建标准群档案并序列化为 JSON 字符串。"""
    return json.dumps(build_group_dossier(group_id), ensure_ascii=False, indent=indent)


def has_group_dossier_data(dossier: dict[str, Any]) -> bool:
    """群档案是否有实质内容。"""
    memory = dossier.get("memory", {})
    stats = dossier.get("stats", {})
    conversation = dossier.get("conversation", {})
    return bool(
        memory.get("summary")
        or memory.get("topics")
        or memory.get("facts")
        or dossier.get("long_term")
        or stats.get("total_messages")
        or conversation.get("stored_messages")
        or dossier.get("members")
    )


def _ts_text(ts: float) -> str:
    if not ts:
        return "未知"
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return "未知"


def format_group_dossier_text(dossier: dict[str, Any]) -> str:
    """把标准群档案渲染成群聊可读文本。"""
    gid = dossier["group_id"]
    persona = dossier["persona"]
    mode = dossier["mode"]
    memory = dossier["memory"]
    stats = dossier["stats"]
    autonomy = dossier["autonomy"]
    members = dossier.get("members", [])
    conversation = dossier["conversation"]

    persona_src = "群绑定" if persona["source"] == "group_binding" else "全局"
    mode_src = "群配置" if mode["source"] == "group" else "全局默认"
    mode_cn = _MODE_CN.get(mode["value"], mode["value"])

    lines = [
        f"🏠 群 {gid} 档案",
        "━━━━━━━━━━━━━━",
        f"🎭 人设：{persona['display_name'] or persona['name'] or '未知'}（{persona_src}）",
        f"⚙️ 模式：{mode_cn}（{mode_src}）",
        f"📊 消息：累计 {stats['total_messages']}，机器人回复 {stats['bot_replies']}",
        f"⏱ 最近活跃：{_ts_text(stats['last_active_ts'])}",
        f"📈 当前频次：{stats['msg_per_minute']:.1f} 条/分（5 分钟均频 {stats['msg_per_5min']:.1f}）",
        f"🎚 自主活跃度：精力 {autonomy['energy']:.2f} / 插话欲 {autonomy['talkativeness']:.2f}"
        f"（{'开启' if autonomy['enabled'] else '关闭'}）",
        f"👥 活跃成员：{len(members)} 人"
        + (
            "（" + "、".join(m["nickname"] or m["user_id"] for m in members[:5]) + "）"
            if members
            else ""
        ),
        f"💬 聊天记录：已存 {conversation['stored_messages']} 条 / "
        f"{conversation['unique_users']} 人",
    ]
    if memory["topics"]:
        lines.append(f"🧠 话题：{'、'.join(memory['topics'][:5])}")
    if memory["summary"]:
        lines.append(f"🧠 摘要：{memory['summary'][:120]}")
    if memory["facts"]:
        lines.append(f"📌 长期事实（{len(memory['facts'])} 条）：")
        lines.extend(f"  · {fact[:80]}" for fact in memory["facts"][:5])
    if dossier["long_term"]:
        lines.append(f"🗂️ 群长期记忆（{len(dossier['long_term'])} 条）：")
        lines.extend(f"  · {item['content'][:80]}" for item in dossier["long_term"][:5])
    lines.append("━━━━━━━━━━━━━━")
    lines.append("💡 /群档案 json 输出标准群档案 JSON")
    return "\n".join(lines)
