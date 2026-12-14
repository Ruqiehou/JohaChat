"""
自主活跃度（自我调节中枢）

让 LLM 周期性「感知」群聊态势，把感知结果换算成一组运行时软参数，
交给决策模型与冷却器消费：

    talkativeness → 回复概率 logit 偏置（愿不愿意插话）
    energy        → 决策阈值偏移 + 冷却惩罚缩放（精力足不足）

设计约束：
1. **零影响基线**：energy / talkativeness 默认等于 baseline，对既有决策完全无影响；
   只有 LLM 真的评估出偏差，才会改动概率与阈值。
2. **平滑可控**：LLM 给的目标值先做「单步幅度限制」，再做「向基线的时间衰减」，
   避免一次判断让机器人突然话痨或突然自闭。
3. **安全边界**：只在 active（主动）模式生效；敏感词、停止词、垃圾拦截都在
   活跃度之前短路，活跃度不能把不该说的话推出去。
4. **可解释可干预**：每群保留 mood/reason/评估次数，`/活跃度` 可查看，
   管理员可 pin（固定数值）/ off（关闭）/ 重置。

存储：data/<实例>/state/activity.json（按群持久化，重启后按时间衰减续算）。
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import threading
import time
from dataclasses import dataclass

from joha.config.logger import tprint
from joha.config.paths import ACTIVITY_FILE
from joha.utils.fileio import atomic_write_json

BASELINE = 0.5

# 配置默认值：config/reply_decision.json 的 "activity" 节可逐项覆盖
_DEFAULTS: dict = {
    "enabled": True,
    "provider_name": "active",      # "active" = 跟随当前对话模型
    "sample_size": 15,              # 累计多少条群消息触发一次评估
    "min_interval_sec": 240,        # 两次评估的最小间隔（秒）
    "history_lines": 12,            # 评估时喂给 LLM 的最近对话行数
    "baseline": BASELINE,
    "decay_tau_sec": 900,           # 向基线回归的时间常数（秒）
    "max_step": 0.15,               # 单次评估允许的最大变化幅度
    "logit_scale": 1.2,             # talkativeness 换算成 logit 的增益
    "threshold_scale": 0.20,        # energy 换算成阈值偏移的幅度
    "cooldown_scale": 0.6,          # energy 对冷却惩罚的缩放强度
    "min": 0.15,
    "max": 0.95,
    "timeout_sec": 12.0,
}


def _cfg() -> dict:
    """读取配置（reply_decision.json 热加载，缺项用默认值补齐）"""
    cfg = dict(_DEFAULTS)
    try:
        from joha.decision.reply_config import reply_cfg

        raw = reply_cfg.activity
        if isinstance(raw, dict):
            cfg.update(raw)
    except Exception:  # noqa: BLE001 - 配置缺失时按默认值工作
        pass
    return cfg


def _clamp(value: float, cfg: dict) -> float:
    low = float(cfg.get("min", 0.0))
    high = float(cfg.get("max", 1.0))
    return max(low, min(high, float(value)))


def _limit(delta: float, limit: float) -> float:
    return max(-limit, min(limit, float(delta)))


@dataclass(frozen=True)
class ActivityBias:
    """活跃度对决策的净影响（中性时各项为 0/1，调用方可据此跳过计算）"""

    enabled: bool = False
    energy: float = BASELINE
    talkativeness: float = BASELINE
    logit_bonus: float = 0.0
    threshold_delta: float = 0.0
    cooldown_scale: float = 1.0
    mood: str = ""
    reason: str = ""

    @property
    def is_neutral(self) -> bool:
        return (
            not self.logit_bonus
            and not self.threshold_delta
            and abs(self.cooldown_scale - 1.0) < 1e-9
        )


NEUTRAL_BIAS = ActivityBias()


@dataclass
class GroupActivity:
    """单个群的自主活跃状态"""

    energy: float = BASELINE
    talkativeness: float = BASELINE
    mood: str = ""
    reason: str = ""
    mode: str = "auto"            # auto（LLM 自主）/ pin（管理员固定）/ off（关闭）
    pinned: float | None = None
    updated_at: float = 0.0
    last_eval_at: float = 0.0
    msg_count: int = 0            # 上次评估之后累计的消息数
    skipped_streak: int = 0       # 连续没接住的搭话次数
    eval_count: int = 0

    def to_dict(self) -> dict:
        return {
            "energy": round(self.energy, 4),
            "talkativeness": round(self.talkativeness, 4),
            "mood": self.mood,
            "reason": self.reason,
            "mode": self.mode,
            "pinned": self.pinned,
            "updated_at": self.updated_at,
            "last_eval_at": self.last_eval_at,
            "msg_count": self.msg_count,
            "skipped_streak": self.skipped_streak,
            "eval_count": self.eval_count,
        }

    @classmethod
    def from_dict(cls, data: dict) -> GroupActivity:
        def _num(key: str, default: float) -> float:
            try:
                return float(data.get(key, default))
            except (TypeError, ValueError):
                return default

        pinned = data.get("pinned")
        try:
            pinned = None if pinned is None else float(pinned)
        except (TypeError, ValueError):
            pinned = None

        mode = str(data.get("mode") or "auto")
        return cls(
            energy=_num("energy", BASELINE),
            talkativeness=_num("talkativeness", BASELINE),
            mood=str(data.get("mood") or ""),
            reason=str(data.get("reason") or ""),
            mode=mode if mode in {"auto", "pin", "off"} else "auto",
            pinned=pinned,
            updated_at=_num("updated_at", 0.0),
            last_eval_at=_num("last_eval_at", 0.0),
            msg_count=int(_num("msg_count", 0)),
            skipped_streak=int(_num("skipped_streak", 0)),
            eval_count=int(_num("eval_count", 0)),
        )


class ActivityController:
    """自主活跃度控制器（模块级单例，注入 path 便于测试）"""

    def __init__(self, path: str | None = None):
        self._path = path or ACTIVITY_FILE
        self._items: dict[str, GroupActivity] = {}
        self._lock = threading.RLock()
        self._client = None
        self._client_key: tuple | None = None
        self._load()

    # ── 持久化 ──────────────────────────────────────────────────────

    def _load(self) -> None:
        try:
            with open(self._path, encoding="utf-8") as f:
                raw = json.load(f)
            for group_id, data in raw.items():
                if isinstance(data, dict):
                    self._items[str(group_id)] = GroupActivity.from_dict(data)
            if self._items:
                tprint("info", f"[活跃度] 已恢复 {len(self._items)} 个群的自主活跃状态")
        except FileNotFoundError:
            return
        except Exception as e:  # noqa: BLE001 - 状态文件损坏时按空状态启动
            tprint("warning", f"[活跃度] 状态加载失败（按空状态启动）: {e}")

    def _save_locked(self) -> None:
        try:
            atomic_write_json(self._path, {gid: item.to_dict() for gid, item in self._items.items()})
        except Exception as e:  # noqa: BLE001
            tprint("warning", f"[活跃度] 状态保存失败: {e}")

    # ── 观测输入 ────────────────────────────────────────────────────

    def _get(self, group_id: str) -> GroupActivity:
        item = self._items.get(group_id)
        if item is None:
            item = GroupActivity()
            self._items[group_id] = item
        return item

    def note_message(self, group_id: str) -> None:
        """累计一条群消息（只做计数，评估由 maybe_evaluate 决定）"""
        if not group_id:
            return
        with self._lock:
            self._get(group_id).msg_count += 1

    def note_reply(self, group_id: str) -> None:
        if not group_id:
            return
        with self._lock:
            self._get(group_id).skipped_streak = 0

    def note_skip(self, group_id: str) -> None:
        if not group_id:
            return
        with self._lock:
            self._get(group_id).skipped_streak += 1

    # ── 对外：决策侧读数 ────────────────────────────────────────────

    def _decayed(self, item: GroupActivity, cfg: dict) -> tuple[float, float]:
        """把状态按「向基线回归」推进到当前时刻（不写回，只计算）"""
        baseline = float(cfg.get("baseline", BASELINE))
        tau = max(float(cfg.get("decay_tau_sec", 900)), 1.0)
        elapsed = time.time() - item.updated_at if item.updated_at else 0.0
        if elapsed <= 0:
            return item.energy, item.talkativeness
        factor = 1.0 - math.exp(-elapsed / tau)
        energy = item.energy + (baseline - item.energy) * factor
        talkativeness = item.talkativeness + (baseline - item.talkativeness) * factor
        return energy, talkativeness

    def snapshot(self, group_id: str) -> tuple[float, float]:
        """当前 (energy, talkativeness)，已含衰减与 pin/off 处理"""
        cfg = _cfg()
        baseline = float(cfg.get("baseline", BASELINE))
        item = self._get(group_id)
        if item.mode == "pin" and item.pinned is not None:
            value = _clamp(item.pinned, cfg)
            return value, value
        if item.mode == "off":
            return baseline, baseline
        return self._decayed(item, cfg)

    def bias(self, group_id: str) -> ActivityBias:
        """换算成对决策的净影响；关闭/中性时返回 NEUTRAL_BIAS（零影响）"""
        if not group_id:
            return NEUTRAL_BIAS
        cfg = _cfg()
        if not cfg.get("enabled", True):
            return NEUTRAL_BIAS

        item = self._get(group_id)
        if item.mode == "off":
            return NEUTRAL_BIAS

        energy, talkativeness = self.snapshot(group_id)
        baseline = float(cfg.get("baseline", BASELINE))
        logit_bonus = (talkativeness - baseline) * 2.0 * float(cfg.get("logit_scale", 1.2))
        threshold_delta = -(energy - baseline) * 2.0 * float(cfg.get("threshold_scale", 0.2))
        cooldown_scale = 1.0 - (energy - baseline) * 2.0 * float(cfg.get("cooldown_scale", 0.6))
        cooldown_scale = max(0.4, min(1.6, cooldown_scale))

        bias = ActivityBias(
            enabled=True,
            energy=energy,
            talkativeness=talkativeness,
            logit_bonus=logit_bonus,
            threshold_delta=threshold_delta,
            cooldown_scale=cooldown_scale,
            mood=item.mood,
            reason=item.reason,
        )
        return NEUTRAL_BIAS if bias.is_neutral else bias

    # ── 对外：调度与评估 ────────────────────────────────────────────

    def due(self, group_id: str) -> bool:
        """是否该做一次 LLM 评估（频率与消息量双门槛）"""
        if not group_id:
            return False
        cfg = _cfg()
        if not cfg.get("enabled", True):
            return False
        item = self._get(group_id)
        if item.mode != "auto":
            return False
        if time.time() - item.last_eval_at < float(cfg.get("min_interval_sec", 240)):
            return False
        return item.msg_count >= int(cfg.get("sample_size", 15))

    async def maybe_evaluate(self, group_id: str) -> bool:
        if not self.due(group_id):
            return False
        return await self.evaluate(group_id)

    async def evaluate(self, group_id: str) -> bool:
        """采集群聊态势 → 问一次 LLM → 平滑写入（失败只退避，不影响业务）"""
        cfg = _cfg()
        item = self._get(group_id)
        client = self._ensure_client(cfg)
        if client is None:
            return False

        prompt = self.build_prompt(self.collect_signals(group_id), group_id)
        try:
            response = await asyncio.wait_for(
                client.call_with_context_async(
                    [{"role": "user", "content": prompt}],
                    temperature=0.2,
                    max_tokens=200,
                ),
                timeout=float(cfg.get("timeout_sec", 12.0)),
            )
        except Exception as e:  # noqa: BLE001 - 评估失败不影响回复链路
            tprint("warning", f"[活跃度] 群{group_id} LLM 评估失败: {e}")
            self._backoff(item)
            return False

        parsed = self.parse_response(response)
        if parsed is None:
            tprint("warning", f"[活跃度] 群{group_id} 响应无法解析: {str(response)[:120]}")
            self._backoff(item)
            return False

        return self.apply_evaluation(
            group_id,
            energy=parsed["energy"],
            talkativeness=parsed["talkativeness"],
            mood=parsed.get("mood", ""),
            reason=parsed.get("reason", ""),
        )

    def _backoff(self, item: GroupActivity) -> None:
        """失败也记账，避免每条消息都重试打满 LLM"""
        with self._lock:
            item.last_eval_at = time.time()
            item.msg_count = 0
            self._save_locked()

    def collect_signals(self, group_id: str) -> dict:
        """采集客观态势（不含 LLM），供提示词与调试使用"""
        from joha.decision.cooldown import cooldown_manager
        from joha.decision.group_state import group_state_manager

        state = group_state_manager.get(group_id)
        now = time.time()
        recent = list(state.message_buffer)
        last5 = [meta for ts, meta in recent if now - ts < 300]
        speakers = {meta.get("user_id") for meta in last5 if not meta.get("is_bot")}
        last20 = [meta for _, meta in recent[-20:]]
        bot_ratio = (
            sum(1 for meta in last20 if meta.get("is_bot")) / len(last20) if last20 else 0.0
        )
        try:
            seconds_since_bot = cooldown_manager.get_group_stats(group_id)["last_reply_seconds_ago"]
            # 从未回复过时该值是「距今 1970 年」级别的数字，按无记录处理
            if seconds_since_bot > 86400:
                seconds_since_bot = -1.0
        except Exception:  # noqa: BLE001
            seconds_since_bot = -1.0

        item = self._get(group_id)
        energy, talkativeness = self.snapshot(group_id)
        return {
            "msg_per_minute": state.msg_per_minute,
            "msg_per_5min": state.msg_per_5min,
            "speakers_5min": len(speakers),
            "bot_ratio_20": bot_ratio,
            "seconds_since_bot": seconds_since_bot,
            "skipped_streak": item.skipped_streak,
            "energy": energy,
            "talkativeness": talkativeness,
            "active_conversation": state.is_active_conversation,
        }

    def build_prompt(self, signals: dict, group_id: str) -> str:
        """把态势压成一段紧凑提示词（控制 token 与延迟）"""
        cfg = _cfg()
        persona = self._persona_name(group_id)
        now = time.localtime()
        weekday = "一二三四五六日"[now.tm_wday]
        hour = now.tm_hour
        daypart = "凌晨" if hour < 6 else "上午" if hour < 12 else "下午" if hour < 18 else "晚上"

        lines = self._recent_dialogue(group_id, int(cfg.get("history_lines", 12)))
        seconds = signals.get("seconds_since_bot", -1)
        since_bot = "无记录" if seconds < 0 else f"{seconds:.0f} 秒"

        return (
            f"你是群聊机器人「{persona or '马苏'}」的自我调节中枢，只输出 JSON。\n\n"
            f"【时间】{time.strftime('%Y-%m-%d %H:%M', now)} 周{weekday} {daypart}\n"
            f"【群聊态势】\n"
            f"- 最近1分钟 {signals['msg_per_minute']:.1f} 条，近5分钟均速 {signals['msg_per_5min']:.1f} 条/分钟\n"
            f"- 近5分钟发言人数 {signals['speakers_5min']} 人，是否存在他人对话 "
            f"{'是' if signals.get('active_conversation') else '否'}\n"
            f"- 最近20条里你自己的占比 {signals['bot_ratio_20']:.0%}\n"
            f"- 距你上次发言 {since_bot}，连续没接住的搭话 {signals.get('skipped_streak', 0)} 次\n"
            f"- 你当前 energy={signals['energy']:.2f} talkativeness={signals['talkativeness']:.2f}"
            f"（基线 {float(cfg.get('baseline', BASELINE)):.2f}）\n"
            f"【最近对话】\n{lines or '（暂无）'}\n\n"
            "【任务】判断此刻你该更主动还是更收敛，输出：\n"
            '{"energy": 0.0-1.0, "talkativeness": 0.0-1.0, "mood": "两字内心情", "reason": "20字内理由"}\n'
            "调高：话题火热且与你相关、有人叫你、冷场但氛围轻松适合起话。\n"
            "调低：别人在私聊式对话、刷屏或争吵、敏感话题、刚被无视、话题与你无关。\n"
        )

    @staticmethod
    def _persona_name(group_id: str) -> str:
        try:
            from joha.managers.persona_manager import resolve_persona

            persona = resolve_persona(group_id or None)
            return str(persona.get("display_name") or persona.get("name") or "")
        except Exception:  # noqa: BLE001
            return ""

    def _recent_dialogue(self, group_id: str, limit: int) -> str:
        try:
            from joha.managers.group_conversation import group_conversation

            records = group_conversation.get_recent_messages(group_id, limit=limit)
        except Exception:  # noqa: BLE001
            return ""
        lines = []
        for rec in records:
            text = str(rec.get("message") or "").replace("\n", " ").strip()
            if not text:
                continue
            who = "我" if rec.get("role") == "assistant" else f"用户{str(rec.get('user_id', ''))[-4:]}"
            lines.append(f"[{who}] {text[:60]}")
        return "\n".join(lines)

    def parse_response(self, response: str) -> dict | None:
        """鲁棒解析 LLM 的 JSON 响应（容忍```json 包裹与前后废话）"""
        if not response:
            return None
        text = str(response).strip()
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None

        def _num(key: str) -> float | None:
            try:
                return max(0.0, min(1.0, float(data.get(key))))
            except (TypeError, ValueError):
                return None

        energy = _num("energy")
        talkativeness = _num("talkativeness")
        if energy is None or talkativeness is None:
            return None
        return {
            "energy": energy,
            "talkativeness": talkativeness,
            "mood": str(data.get("mood") or "")[:12],
            "reason": str(data.get("reason") or "")[:40],
        }

    def apply_evaluation(
        self,
        group_id: str,
        *,
        energy: float,
        talkativeness: float,
        mood: str = "",
        reason: str = "",
        source: str = "llm",
    ) -> bool:
        """把目标值平滑写入状态：先按单步上限靠拢，再整体 clamp 到安全区间"""
        cfg = _cfg()
        step = float(cfg.get("max_step", 0.15))
        with self._lock:
            item = self._get(group_id)
            current_energy, current_talk = self._decayed(item, cfg)
            item.energy = _clamp(current_energy + _limit(energy - current_energy, step), cfg)
            item.talkativeness = _clamp(
                current_talk + _limit(talkativeness - current_talk, step), cfg
            )
            item.mood = (mood or "")[:12]
            item.reason = (reason or "")[:40]
            item.updated_at = time.time()
            item.last_eval_at = item.updated_at
            item.msg_count = 0
            item.eval_count += 1
            snapshot = (item.energy, item.talkativeness)
            self._save_locked()

        tprint(
            "info",
            f"[活跃度] 群{group_id} 自主调节({source}) → energy={snapshot[0]:.2f} "
            f"talk={snapshot[1]:.2f} | {item.mood} {item.reason}".rstrip(),
        )
        return True

    # ── 人工干预 ────────────────────────────────────────────────────

    def set_mode(self, group_id: str, mode: str) -> None:
        if mode not in {"auto", "pin", "off"}:
            raise ValueError(f"无效的活跃度模式: {mode}")
        with self._lock:
            item = self._get(group_id)
            item.mode = mode
            if mode != "pin":
                item.pinned = None
            item.msg_count = 0
            self._save_locked()

    def pin(self, group_id: str, value: float) -> None:
        value = max(0.0, min(1.0, float(value)))
        with self._lock:
            item = self._get(group_id)
            item.mode = "pin"
            item.pinned = value
            item.energy = value
            item.talkativeness = value
            item.updated_at = time.time()
            item.reason = "管理员固定"
            self._save_locked()

    def reset(self, group_id: str) -> None:
        with self._lock:
            self._items[group_id] = GroupActivity()
            self._save_locked()

    # ── 展示 ────────────────────────────────────────────────────────

    def _status_text(self, group_id: str) -> str:
        item = self._get(group_id)
        if item.mode == "off":
            return "已关闭（固定基线）"
        if item.mode == "pin":
            pinned = item.pinned if item.pinned is not None else BASELINE
            return f"手动固定 {pinned:.2f}"
        return "自主调节（LLM 感知）"

    def brief(self, group_id: str) -> str:
        """一行摘要，供 /群状态 使用"""
        try:
            bias = self.bias(group_id)
        except Exception:  # noqa: BLE001
            return "自主活跃度: 不可用"
        energy, talkativeness = self.snapshot(group_id)
        mood = f"「{bias.mood}」" if bias.mood else ""
        return (
            f"自主活跃度: 精力 {energy:.2f} / 插话欲 {talkativeness:.2f} {mood}"
            f" | {self._status_text(group_id)}"
        )

    def describe(self, group_id: str) -> str:
        """多行详情，供 /活跃度 使用"""
        cfg = _cfg()
        item = self._get(group_id)
        energy, talkativeness = self.snapshot(group_id)
        bias = self.bias(group_id)
        last_eval = (
            f"{time.strftime('%H:%M:%S', time.localtime(item.last_eval_at))}（累计 {item.eval_count} 次）"
            if item.last_eval_at
            else "尚未评估"
        )
        enabled = "开启" if cfg.get("enabled", True) else "配置层已关闭"
        return (
            f"🎚 群 {group_id} 自主活跃度\n"
            f"━━━━━━━━━━━━━━\n"
            f"状态: {self._status_text(group_id)}｜总开关: {enabled}\n"
            f"精力 energy: {energy:.2f}｜插话欲 talkativeness: {talkativeness:.2f}"
            f"（基线 {float(cfg.get('baseline', BASELINE)):.2f}）\n"
            f"决策影响: logit {bias.logit_bonus:+.2f}｜阈值 {bias.threshold_delta:+.2f}"
            f"｜冷却 ×{bias.cooldown_scale:.2f}\n"
            f"心情: {item.mood or '—'}｜理由: {item.reason or '—'}\n"
            f"上次评估: {last_eval}｜待评估消息: {item.msg_count}"
            f"｜连续未接: {item.skipped_streak}\n"
            f"━━━━━━━━━━━━━━\n"
            f"用法: /活跃度 auto | off | 0-1 数值 | 重置"
        )

    # ── LLM 客户端 ──────────────────────────────────────────────────

    def _ensure_client(self, cfg: dict):
        """用对话模型（或配置指定 provider）做评估，客户端按 (name, model) 缓存"""
        try:
            from joha.config.config_manager import config

            name = str(cfg.get("provider_name") or "active")
            if name == "active":
                name = config.get_active_provider_name(role="chat") or ""
            providers = [p for p in config.get_llm_providers(role="chat") if not p.get("disabled")]
            provider = next((p for p in providers if p.get("name") == name), None)
            if provider is None:
                tprint("warning", f"[活跃度] 未找到可用 provider '{name}'，跳过自主调节")
                return None

            model = str(provider.get("model", ""))
            key = (name, model)
            if self._client is not None and self._client_key == key:
                return self._client

            from joha.ai.clients import OpenAICompatibleClient

            self._client = OpenAICompatibleClient(
                api_key=provider.get("api_key", ""),
                base_url=provider.get("base_url", ""),
                model=model,
                enable_tools=False,
                disable_thinking="deepseek" in model.lower(),
            )
            self._client_key = key
            tprint("info", f"[活跃度] 评估模型: {name} ({model})")
            return self._client
        except Exception as e:  # noqa: BLE001
            tprint("warning", f"[活跃度] 构建评估客户端失败: {e}")
            return None


activity_controller = ActivityController()
