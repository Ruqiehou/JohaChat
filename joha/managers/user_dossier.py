"""群友个人档案（标准 JSON）—— 整合画像、长期记忆与聊天风格。

统一出口：
- ``build_dossier(user_id)``      构建标准档案 dict（结构见 ``joha/schemas/user_dossier.schema.json``）
- ``dossier_to_json(user_id)``    序列化为 JSON 字符串
- ``validate_dossier(data)``      按 JSON Schema 校验，返回错误列表
- ``validate_profile(profile)``   按 ``user_profile.schema.json`` 校验画像记录

档案整合了三处数据，避免调用方各自拼装：
1. 用户画像 ``joha.managers.user_profile``（身份 / 统计 / 标签 / 标志）
2. 用户作用域长期记忆 ``joha.memory.long_term.list_user_items``
3. 聊天风格摘要 ``joha.managers.style_learner``
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from joha.schemas.loader import validate_with_schema

DOSSIER_SCHEMA_VERSION = 1

DOSSIER_SCHEMA = "user_dossier.schema.json"
PROFILE_SCHEMA = "user_profile.schema.json"
LONG_TERM_ITEM_SCHEMA = "long_term_item.schema.json"
LONG_TERM_STORE_SCHEMA = "long_term_store.schema.json"

_ACTIVITY_LEVELS = ("inactive", "low", "moderate", "active", "very_active")


def validate_dossier(data: Any) -> list[str]:
    return validate_with_schema(data, DOSSIER_SCHEMA)


def validate_profile(data: Any) -> list[str]:
    return validate_with_schema(data, PROFILE_SCHEMA)


def _empty_stats() -> dict[str, Any]:
    return {
        "activity_level": "inactive",
        "total_messages": 0,
        "total_interactions": 0,
        "avg_message_length": 0.0,
        "question_ratio": 0.0,
        "most_active_hour": None,
        "sentiment": {"average": 0.0, "trend": "stable", "latest": 0.0},
        "score": 0.0,
    }


def _stats_from_profile(profile: Any) -> dict[str, Any]:
    if profile is None:
        return _empty_stats()
    sentiment = profile.sentiment
    level = profile.get_activity_level()
    if level not in _ACTIVITY_LEVELS:
        level = "inactive"
    return {
        "activity_level": level,
        "total_messages": int(profile.total_messages),
        "total_interactions": int(profile.total_interactions),
        "avg_message_length": round(float(profile.avg_message_length), 1),
        "question_ratio": round(profile.question_count / max(profile.total_messages, 1), 2),
        "most_active_hour": profile.get_most_active_hour(),
        "sentiment": {
            "average": round(sentiment.average, 2),
            "trend": sentiment.trend,
            "latest": round(sentiment.latest, 2),
        },
        "score": round(profile.score(), 2),
    }


def _clamp(value: Any, low: float = 0.0, high: float = 1.0) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return low
    return max(low, min(high, num))


def _style_summary(user_id: str) -> dict[str, Any] | None:
    """把风格学习数据归一化为标准摘要；无风格返回 None。"""
    raw = None
    try:
        from joha.managers.user_profile import user_profile_manager

        profile = user_profile_manager.peek(user_id)
        if profile is not None and isinstance(profile.style, dict) and profile.style:
            raw = profile.style
    except Exception:  # noqa: BLE001 - 画像不可用时回退风格学习器
        raw = None

    if not raw:
        try:
            from joha.managers.style_learner import style_learner

            styles = getattr(style_learner, "styles", None)
            if not isinstance(styles, dict):
                styles = {}
            if user_id not in styles and hasattr(style_learner, "get_user_style_prompt"):
                # 兼容尚未迁移的旧 style.json：按需加载并迁入画像
                style_learner.get_user_style_prompt(user_id)
            raw = styles.get(user_id)
        except Exception:  # noqa: BLE001 - 风格不可用不影响档案
            raw = None
    if not raw:
        return None

    active_hours = raw.get("active_hours") or {}
    if hasattr(active_hours, "items"):
        try:
            ordered = sorted(active_hours.items(), key=lambda kv: kv[1], reverse=True)
            top_hours = [str(int(h)) for h, _ in ordered[:3]]
        except (TypeError, ValueError):
            top_hours = []
    else:
        top_hours = []

    sentence_types_raw = raw.get("sentence_types") or {}
    if hasattr(sentence_types_raw, "most_common"):
        sentence_types_raw = dict(sentence_types_raw)
    sentence_types: dict[str, int] = {}
    if isinstance(sentence_types_raw, dict):
        for key, count in sentence_types_raw.items():
            try:
                sentence_types[str(key)] = max(0, int(count))
            except (TypeError, ValueError):
                continue

    punctuation_raw = raw.get("punctuation_avg") or {}
    punctuation_avg: dict[str, float] = {}
    if isinstance(punctuation_raw, dict):
        for key, value in punctuation_raw.items():
            try:
                punctuation_avg[str(key)] = round(max(0.0, float(value)), 3)
            except (TypeError, ValueError):
                continue

    return {
        "message_count": int(raw.get("message_count", 0) or 0),
        "avg_length": round(float(raw.get("avg_length", 0) or 0), 1),
        "emoji_usage": round(_clamp(raw.get("emoji_usage", 0.0)), 3),
        "common_particles": [str(p) for p in (raw.get("common_particles") or [])][:5],
        "common_slang": [str(s) for s in (raw.get("common_slang") or [])][:5],
        "sentence_types": sentence_types,
        "punctuation_avg": punctuation_avg,
        "english_ratio": round(_clamp(raw.get("english_ratio", 0.0)), 3),
        "network_slang_usage": round(_clamp(raw.get("network_slang_usage", 0.0)), 3),
        "formality_score": round(_clamp(raw.get("formality_score", 0.0)), 3),
        "humor_score": round(_clamp(raw.get("humor_score", 0.0)), 3),
        "sentiment_score": round(_clamp(raw.get("sentiment_score", 0.5)), 3),
        "active_hours": top_hours,
        "vocabulary": [str(v) for v in (raw.get("vocabulary") or [])][:8],
    }


def _user_memories(user_id: str, limit: int = 50) -> list[dict[str, Any]]:
    try:
        from joha.memory.long_term import long_term_memory

        items = long_term_memory.list_user_items(user_id, limit=limit)
    except Exception:  # noqa: BLE001 - 记忆不可用不影响档案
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
        if item.get("content")
    ]


def build_dossier(user_id: str) -> dict[str, Any]:
    """构建某个群友的标准档案 dict（只读，不创建画像）。"""
    from joha.managers.user_profile import user_profile_manager

    uid = str(user_id)
    profile = user_profile_manager.peek(uid)

    return {
        "schema_version": DOSSIER_SCHEMA_VERSION,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "user_id": uid,
        "label": user_profile_manager.label(uid),
        "profile_summary": profile.profile_summary if profile else "",
        "identity": {
            "nickname": profile.nickname if profile else "",
            "groups": list(profile.groups) if profile else [],
            "first_seen_ts": float(profile.first_seen_ts) if profile else 0.0,
            "last_seen_ts": float(profile.last_seen_ts) if profile else 0.0,
        },
        "stats": _stats_from_profile(profile),
        "tags": {
            "tags": list(profile.tags) if profile else [],
            "interests": list(profile.interests) if profile else [],
            "personality_traits": list(profile.personality_traits) if profile else [],
            "preferred_style": profile.preferred_style if profile else "",
        },
        "style": _style_summary(uid),
        "memories": _user_memories(uid),
        "flags": {
            "is_blocked": bool(profile.is_blocked) if profile else False,
            "is_vip": bool(profile.is_vip) if profile else False,
        },
    }


def dossier_to_json(user_id: str, indent: int = 2) -> str:
    """构建标准档案并序列化为 JSON 字符串。"""
    return json.dumps(build_dossier(user_id), ensure_ascii=False, indent=indent)


_ACTIVITY_CN = {
    "very_active": "非常活跃",
    "active": "活跃",
    "moderate": "中等",
    "low": "低频",
    "inactive": "不活跃",
}
_TREND_CN = {"rising": "上升", "stable": "稳定", "falling": "下降"}
_SENTENCE_TYPE_CN = {
    "statement": "陈述",
    "question": "提问",
    "exclamation": "感叹",
    "trailing": "省略",
}


def _hour_range(hour: int) -> str:
    if 6 <= hour < 12:
        return "上午"
    if 12 <= hour < 18:
        return "下午"
    if 18 <= hour < 24:
        return "晚上"
    return "凌晨"


def _style_lines(style: dict[str, Any]) -> list[str]:
    """聊天风格段落：与旧 /风格 报告等价，合并进画像展示。"""
    sentence_types = style.get("sentence_types") or {}
    top_types = sorted(sentence_types.items(), key=lambda kv: kv[1], reverse=True)[:3]
    type_str = "、".join(
        f"{_SENTENCE_TYPE_CN.get(t, t)}({c})" for t, c in top_types
    ) or "无"

    punct = style.get("punctuation_avg") or {}
    punct_parts = []
    if punct.get("tilde", 0) > 0.3:
        punct_parts.append("波浪号~")
    if punct.get("ellipsis", 0) > 0.2:
        punct_parts.append("省略号...")
    if punct.get("exclamation", 0) > 0.3:
        punct_parts.append("感叹号!")
    punct_str = "、".join(punct_parts) if punct_parts else "无特殊偏好"

    formality = style.get("formality_score", 0)
    humor = style.get("humor_score", 0)
    sentiment = style.get("sentiment_score", 0.5)
    formality_desc = "正式礼貌" if formality > 0.6 else "比较随意" if formality < 0.3 else "适中"
    humor_desc = "幽默感强" if humor > 0.5 else "有点幽默" if humor > 0.3 else "较少幽默"
    sentiment_desc = "积极正面" if sentiment > 0.7 else "偏消极" if sentiment < 0.3 else "中性"

    hour_ranges = []
    for hour in style.get("active_hours") or []:
        try:
            hour_ranges.append(_hour_range(int(hour)))
        except (TypeError, ValueError):
            continue
    active_str = "、".join(dict.fromkeys(hour_ranges)) or "未知"

    slang = style.get("common_slang") or []
    slang_line = "是" if style.get("network_slang_usage", 0) > 0.2 else "否"
    if slang:
        slang_line += f"（{'、'.join(slang[:3])}）"
    vocab = "、".join(style.get("vocabulary") or []) or "无"

    return [
        "🗣️ 聊天风格",
        f"  消息数：{style['message_count']}",
        f"  平均长度：{style['avg_length']}字",
        f"  表情使用率：{style['emoji_usage'] * 100:.0f}%",
        f"  语气词：{'、'.join(style.get('common_particles') or []) or '无'}",
        f"  句子类型：{type_str}",
        f"  标点习惯：{punct_str}",
        f"  中英混用：{style.get('english_ratio', 0.0) * 100:.0f}%",
        f"  网络用语：{slang_line}",
        f"  正式程度：{formality_desc}",
        f"  幽默风格：{humor_desc}",
        f"  情感倾向：{sentiment_desc}",
        f"  活跃时段：{active_str}",
        f"  常用词汇：{vocab}",
    ]


def has_dossier_data(dossier: dict[str, Any]) -> bool:
    """档案里是否有实质内容（避免对完全陌生的人输出空档案）。"""
    identity = dossier.get("identity", {})
    stats = dossier.get("stats", {})
    tags = dossier.get("tags", {})
    return bool(
        identity.get("nickname")
        or stats.get("total_messages")
        or tags.get("tags")
        or tags.get("interests")
        or tags.get("personality_traits")
        or dossier.get("profile_summary")
        or dossier.get("style")
        or dossier.get("memories")
    )


def format_dossier_text(dossier: dict[str, Any]) -> str:
    """把标准档案渲染成群聊可读文本（/画像 与 user_profile 工具共用）。"""
    identity = dossier["identity"]
    stats = dossier["stats"]
    tags = dossier["tags"]
    sentiment = stats["sentiment"]
    memories = [m["content"] for m in dossier.get("memories", [])]
    style = dossier.get("style")

    lines = [
        f"👤 {identity['nickname'] or '未知昵称'}（QQ {dossier['user_id']}）的档案",
        "━━━━━━━━━━━━━━",
    ]
    if dossier.get("profile_summary"):
        lines.append(f"📝 人物速写：{dossier['profile_summary']}")
    lines.append(
        f"📊 活跃度：{_ACTIVITY_CN.get(stats['activity_level'], stats['activity_level'])}"
        f"（消息 {stats['total_messages']} 条，平均 {stats['avg_message_length']} 字）"
    )
    lines.append(f"❓ 提问比例：{stats['question_ratio'] * 100:.0f}%")
    hour = stats.get("most_active_hour")
    if hour is not None:
        lines.append(f"⏰ 常活跃时段：{hour} 点")
    lines.append(
        f"😊 情绪：平均 {sentiment['average']}"
        f"（{_TREND_CN.get(sentiment['trend'], sentiment['trend'])}）"
    )
    lines.append(f"🏷️ 标签：{'、'.join(tags['tags']) if tags['tags'] else '无'}")
    lines.append(f"💡 兴趣：{'、'.join(tags['interests']) if tags['interests'] else '未知'}")
    lines.append(
        f"🎭 性格：{'、'.join(tags['personality_traits']) if tags['personality_traits'] else '未知'}"
    )
    lines.append(f"✨ 偏好风格：{tags['preferred_style'] or '未设置'}")
    if style:
        lines.extend(_style_lines(style))
    if memories:
        lines.append("🗂️ 长期记忆：")
        lines.extend(f"  · {m}" for m in memories)
    else:
        lines.append("🗂️ 长期记忆：暂无")
    lines.append("━━━━━━━━━━━━━━")
    return "\n".join(lines)
