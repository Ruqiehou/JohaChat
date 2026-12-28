"""
智能分句器 —— 把 LLM 的整段回复拆成若干条像真人连发的短消息。

主路径：LLM 辅助断句（更贴近真人的换气与断句习惯）
回退：规则断句（LLM 未启用 / 超时 / 输出不合规时）

约束：断句只调整切分位置，绝不增删任何字符。
记录侧（history / conversations）仍保存完整回复，分句只影响发送环节。
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import re

from joha.config.logger import tprint
from joha.config.paths import MAIN_CONFIG_FILE, MESSAGE_SPLIT_FILE

# ── 配置（按 mtime 热读，改 message_split.json 即生效）────────────────────
# 优先读独立文件 message_split.json；不存在时回退到 config.json 的同名段。

_CACHE_MTIME: float = -1.0
_CACHE_PATH: str = ""
_CACHE_CFG: dict = {}

_DEFAULTS: dict = {
    "enabled": True,
    "mode": "llm",            # llm | rule
    "provider_name": "active",
    "timeout": 12.0,
    "max_segments": 6,
    "min_length": 4,
    "max_length": 60,
    "llm_min_length": 24,     # 短于此长度的回复不浪费一次 LLM 调用
    "delay_min": 0.6,
    "delay_max": 1.8,
    "delay_per_char": 0.04,
    "delay_cap": 4.0,
}

_SPLIT_PROMPT = """你是一个聊天消息断句助手。把下面这段回复拆成若干条真人会分开发送的短消息。

要求：
1. 只能在合适的位置断开，严禁增删改任何字符、标点或空格
2. 每条尽量是一句完整的话，条数不超过 {max_segments} 条
3. 不要拆开数字、网址、代码片段、表情符号、引号或书名号内部
4. 保持原有顺序

只输出 JSON 数组，例如：["第一条","第二条"]

待拆分文本：
{text}"""


def _load_cfg() -> dict:
    global _CACHE_MTIME, _CACHE_PATH, _CACHE_CFG
    try:
        # 拆分文件优先；主配置仅在拆分文件缺失时作为旧布局回退
        path = MESSAGE_SPLIT_FILE if os.path.exists(MESSAGE_SPLIT_FILE) else MAIN_CONFIG_FILE
        if not os.path.exists(path):
            return dict(_DEFAULTS)
        mtime = os.path.getmtime(path)
        if mtime == _CACHE_MTIME and path == _CACHE_PATH:
            return _CACHE_CFG
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        # 独立文件内容即该段本身；主配置回退时取 message_split 段
        section = data if path == MESSAGE_SPLIT_FILE else (data.get("message_split") or {})
        cfg = dict(_DEFAULTS)
        if isinstance(section, dict):
            cfg.update(section)
        _CACHE_CFG = cfg
        _CACHE_MTIME = mtime
        _CACHE_PATH = path
        return cfg
    except Exception as e:  # noqa: BLE001 - 配置异常退回默认值，不影响发送
        tprint("debug", f"[分句] 配置读取失败，使用默认值: {e}")
        return dict(_DEFAULTS)


# ── 规则断句 ─────────────────────────────────────────────────────────────

# 句末标点（含连续省略号/波浪号），后接收尾引号括号一并归入前一段
_BOUNDARY = re.compile(r"[。！？!?…~～；;\n]+[\"'”’）)》」』】]*")

# 这些片段内部禁止断开
_PROTECT_PATTERNS = (
    re.compile(r"```.*?```", re.S),
    re.compile(r"`[^`\n]+`"),
    re.compile(r"https?://\S+"),
    re.compile(r"\d+\.\d+"),
)

# 逗号级兜底切点
_COMMA = re.compile(r"(?<=[，、,])")


def _protected_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for pat in _PROTECT_PATTERNS:
        for m in pat.finditer(text):
            spans.append((m.start(), m.end()))
    return spans


def _in_spans(spans: list[tuple[int, int]], pos: int) -> bool:
    return any(start <= pos < end for start, end in spans)


def _signature(text: str) -> str:
    """忽略空白后的文本指纹，用于校验断句没有增删内容。"""
    return re.sub(r"\s+", "", text)


def _merge_short(pieces: list[str], min_len: int, max_len: int) -> list[str]:
    merged: list[str] = []
    for p in pieces:
        if merged and len(merged[-1]) < min_len and len(merged[-1]) + len(p) <= max_len:
            merged[-1] += p
        else:
            merged.append(p)
    if (
        len(merged) >= 2
        and len(merged[-1]) < min_len
        and len(merged[-1]) + len(merged[-2]) <= max_len
    ):
        merged[-2] += merged.pop()
    return merged


def _merge_to_limit(pieces: list[str], max_segments: int) -> list[str]:
    """超出条数上限时从尾部合并，保证内容不丢。"""
    out = list(pieces)
    while len(out) > max_segments:
        out[-2] += out.pop()
    return out


def _hard_split(piece: str, max_len: int) -> list[str]:
    if len(piece) <= max_len:
        return [piece]
    chunks: list[str] = []
    for part in _COMMA.split(piece):
        if not part:
            continue
        while len(part) > max_len:
            chunks.append(part[:max_len])
            part = part[max_len:]
        if part:
            chunks.append(part)
    return chunks


def rule_split(text: str, min_len: int, max_len: int) -> list[str]:
    """纯规则断句：句末标点切分 → 合并过短片段 → 超长句按逗号/定长兜底。"""
    spans = _protected_spans(text)
    pieces: list[str] = []
    start = 0
    for m in _BOUNDARY.finditer(text):
        if _in_spans(spans, m.start()):
            continue
        pieces.append(text[start:m.end()])
        start = m.end()
    if start < len(text):
        pieces.append(text[start:])

    pieces = [p.strip() for p in pieces if p.strip()]
    pieces = _merge_short(pieces, min_len, max_len)

    out: list[str] = []
    for p in pieces:
        out.extend(_hard_split(p, max_len))
    return [p for p in out if p.strip()]


# ── 分句器 ───────────────────────────────────────────────────────────────


class SentenceSplitter:
    """LLM 辅助分句 + 规则回退，输出可直接逐条发送的文本段。"""

    def __init__(self):
        self._client_cache: dict[tuple[str, str], object] = {}

    # ── 对外接口 ──

    async def split(self, text: str) -> list[str]:
        text = (text or "").strip()
        if not text:
            return []

        cfg = _load_cfg()
        if not cfg.get("enabled", True):
            return [text]

        max_segments = int(cfg.get("max_segments", 6))
        min_len = int(cfg.get("min_length", 4))
        max_len = int(cfg.get("max_length", 60))

        if cfg.get("mode", "llm") == "llm" and self._needs_llm(text, cfg):
            segments = await self._llm_split(text, cfg)
            if segments:
                segments = [s.strip() for s in segments if s and s.strip()]
                segments = _merge_short(segments, min_len, max_len)
                segments = _merge_to_limit(segments, max_segments)
                if segments:
                    return segments

        segments = rule_split(text, min_len, max_len)
        segments = _merge_to_limit(segments, max_segments)
        return segments or [text]

    def delay_for(self, segment: str) -> float:
        """发送某一段之前应等待的「打字延迟」（秒）。"""
        cfg = _load_cfg()
        low = float(cfg.get("delay_min", 0.6))
        high = float(cfg.get("delay_max", 1.8))
        if high < low:
            low, high = high, low
        base = random.uniform(low, high)
        extra = len(segment or "") * float(cfg.get("delay_per_char", 0.04))
        return max(0.0, min(base + extra, float(cfg.get("delay_cap", 4.0))))

    # ── 内部：LLM 路径 ──

    @staticmethod
    def _needs_llm(text: str, cfg: dict) -> bool:
        if len(text) < int(cfg.get("llm_min_length", 24)):
            return False
        return bool(_BOUNDARY.search(text)) or len(text) > int(cfg.get("max_length", 60))

    def _build_client(self, cfg: dict):
        from joha.ai.clients import create_client_from_provider
        from joha.config.config_manager import config as config_manager

        wanted = str(cfg.get("provider_name", "active") or "active")
        if wanted == "active":
            provider = config_manager.get_active_provider(role="chat")
        else:
            provider = next(
                (
                    p for p in config_manager.get_llm_providers("chat")
                    if p.get("name") == wanted and not p.get("disabled", False)
                ),
                None,
            )
        if not provider:
            return None

        key = (str(provider.get("name", "")), str(provider.get("model", "")))
        cached = self._client_cache.get(key)
        if cached is not None:
            return cached
        client = create_client_from_provider(
            provider, enable_tools=False, disable_thinking=True,
        )
        self._client_cache[key] = client
        return client

    async def _llm_split(self, text: str, cfg: dict) -> list[str] | None:
        client = self._build_client(cfg)
        if client is None:
            tprint("debug", "[分句] 未找到可用 provider，回退规则断句")
            return None

        prompt = _SPLIT_PROMPT.format(
            max_segments=int(cfg.get("max_segments", 6)), text=text,
        )
        try:
            response = await asyncio.wait_for(
                client.call_with_context_async(
                    [{"role": "user", "content": prompt}],
                    temperature=0.1,
                    max_tokens=min(1200, len(text) * 3 + 200),
                ),
                timeout=float(cfg.get("timeout", 12.0)),
            )
        except asyncio.TimeoutError:
            tprint("warning", "[分句] LLM 断句超时，回退规则断句")
            return None
        except Exception as e:  # noqa: BLE001 - 断句失败不应影响回复发送
            tprint("warning", f"[分句] LLM 断句失败，回退规则断句: {e}")
            return None

        segments = self._extract_segments(response)
        if not segments:
            tprint("warning", f"[分句] LLM 输出无法解析，回退规则断句: {str(response)[:120]}")
            return None

        if _signature("".join(segments)) != _signature(text):
            tprint("warning", "[分句] LLM 断句结果与原文不一致，回退规则断句")
            return None

        tprint("debug", f"[分句] LLM 断句 {len(segments)} 段")
        return segments

    @staticmethod
    def _extract_segments(response: str) -> list[str] | None:
        if not response:
            return None
        raw = response.strip()
        if raw.startswith("```"):
            parts = raw.split("```", 2)
            if len(parts) >= 3:
                raw = parts[1].strip()
                if raw.startswith("json"):
                    raw = raw[4:].strip()

        candidates = [raw]
        start = raw.find("[")
        end = raw.rfind("]")
        if start != -1 and end > start:
            candidates.append(raw[start:end + 1])

        for cand in candidates:
            try:
                data = json.loads(cand)
            except json.JSONDecodeError:
                continue
            if isinstance(data, list) and data and all(isinstance(x, str) for x in data):
                return data
        return None


sentence_splitter = SentenceSplitter()
