# 标准 JSON 与群友档案

本文档说明「群友个人档案」等数据的标准 JSON 结构与校验方式。
Schema 文件位于 `joha/schemas/`（JSON Schema Draft 2020-12），由 `joha.managers.user_dossier`（群友档案）与 `joha.managers.group_dossier`（群档案）统一构建与校验；加载与校验工具在 `joha/schemas/loader.py`。

| Schema 文件 | 用途 |
|------|------|
| `joha/schemas/user_dossier.schema.json` | **群友个人档案（统一标准 JSON）**，整合画像 + 长期记忆 + 聊天风格 |
| `joha/schemas/user_profile.schema.json` | 用户画像持久化记录（`user_profiles.json` 的单个 profile） |
| `joha/schemas/long_term_item.schema.json` | 长期记忆单条记录 |
| `joha/schemas/long_term_store.schema.json` | 长期记忆存储文件（`long_term.json`） |
| `joha/schemas/group_dossier.schema.json` | **群档案（统一标准 JSON）**，整合群记忆 + 群长期记忆 + 模式 + 人设 + 状态 + 成员 + 活跃度 |
| `joha/schemas/group_memory.schema.json` | 群聊记忆记录（`memory/group_<群号>.json`） |

## 1. 群友个人档案（user_dossier）

统一出口：`joha.managers.user_dossier.build_dossier(user_id)` → dict，`dossier_to_json(user_id)` → JSON 字符串。

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-14 19:40:00",
  "user_id": "123456",
  "label": "用户小明(123456)",
  "profile_summary": "最近常在深夜冒泡，聊驾校和冒菜，嘴硬但会接梗。",
  "identity": {
    "nickname": "小明",
    "groups": ["1057020972"],
    "first_seen_ts": 1794802502.69,
    "last_seen_ts": 1794802709.58
  },
  "stats": {
    "activity_level": "low",
    "total_messages": 3,
    "total_interactions": 3,
    "avg_message_length": 179.3,
    "question_ratio": 0.67,
    "most_active_hour": 12,
    "sentiment": {"average": 0.67, "trend": "falling", "latest": 0.0},
    "score": 0.33
  },
  "tags": {
    "tags": ["学霸"],
    "interests": ["打游戏"],
    "personality_traits": ["夜猫子"],
    "preferred_style": "casual"
  },
  "style": {
    "message_count": 120,
    "avg_length": 18.5,
    "emoji_usage": 0.2,
    "common_particles": ["啊", "吧"],
    "common_slang": ["666"],
    "sentence_types": {"statement": 90, "question": 20, "exclamation": 10},
    "punctuation_avg": {"ellipsis": 0.05, "comma": 2.1, "period": 0.2,
                        "exclamation": 0.4, "question": 0.3, "tilde": 0.35},
    "english_ratio": 0.06,
    "network_slang_usage": 0.25,
    "formality_score": 0.1,
    "humor_score": 0.6,
    "sentiment_score": 0.7,
    "active_hours": ["22", "20", "18"],
    "vocabulary": ["开黑", "吃饭"]
  },
  "memories": [
    {"id": "aa04bcd6", "content": "我叫小明", "kind": "fact",
     "source": "explicit", "updated_at": "2026-12-14 19:00:00"}
  ],
  "flags": {"is_blocked": false, "is_vip": false}
}
```

说明：

- `schema_version`：档案标准版本号，当前 `1`（`user_dossier.DOSSIER_SCHEMA_VERSION`）。
- `stats.activity_level`：`inactive / low / moderate / active / very_active`。
- `stats.sentiment.trend`：`rising / stable / falling`。
- `style`：尚未学到聊天风格时为 `null`；已完整并入画像（原 `/风格` 报告的句子类型、标点习惯、语言特点、活跃时段、常用词汇均在此）。
- `memories`：仅用户作用域（`scope = user`）的长期记忆条目，最多 50 条。
- `generated_at` 固定格式 `YYYY-MM-DD HH:MM:SS`。

### 获取方式

- 群命令：`/画像 QQ号 json`（或 `/画像 json` 查自己；也支持 `/画像 昵称`、`/画像 @某人`）直接返回档案 JSON。
- AI 工具：`user_profile`，参数 `{"query": "QQ号或昵称", "format": "json"}`。
- 代码：`from joha.managers.user_dossier import build_dossier, dossier_to_json, validate_dossier`。

## 2. 用户画像记录（user_profile）

字段与 `joha.managers.user_profile.UserProfile.to_dict()` 一一对应（共 24 个字段）：
`user_id, nickname, first_seen_ts, last_seen_ts, groups, total_interactions, last_interaction_ts,
total_messages, total_replies_received, avg_message_length, message_length_sum, question_count,
command_count, hour_distribution(24), sentiment_history(≤20), tags(≤10), interests(≤10),
personality_traits(≤5), preferred_style, style, profile_summary, profile_summary_updated_at,
is_blocked, is_vip`。

其中 `style` 为聊天风格学习原始数据（原 `users/<QQ>/style.json` 内容）；
`profile_summary` 为 LLM 画像整理生成的人物速写，`profile_summary_updated_at` 为其更新时间。

持久化文件：`data/instances/<实例>/config/user_profiles.json`，v4 标准信封：

```json
{
  "schema_version": 4,
  "updated_at": "2026-12-14 21:00:00",
  "profiles": {
    "123456": { "user_id": "123456", "nickname": "小明", "style": {"message_count": 120},
                "profile_summary": "最近常在深夜冒泡……", "...": "..." }
  }
}
```

兼容性：v1 平铺格式、v2 / v3 信封均可直接加载，下次保存时自动转为 v4 信封。

### LLM 画像整理

- 模块：`joha.managers.profile_refresher.ProfileRefresher`（单例 `profile_refresher`）
- 触发：学习阶段收到群消息后按群节流调用 `maybe_refresh(group_id)`，每群默认间隔 1800 秒、至少 20 条消息
- 配置：`config/profile_refresh.json`（`enabled/min_interval/min_messages/max_messages/max_users/max_user_messages/min_user_messages/temperature/max_tokens`）
- 输入：本群最近活跃用户（默认最多 5 人）的发言 + 当前画像；输出严格 JSON
- 输出字段：`summary`、`interests`、`personality_traits`、`tags`、`preferred_style`、`evidence`
- 写回规则：
  - 代码校验长度与数量上限（summary ≤160 字，interests ≤5，personality_traits ≤3，tags ≤3，单项 ≤20 字）
  - 标签/兴趣/性格为合并追加，不覆盖已有项；`preferred_style` 仅在原为空且值合法时写入
  - `evidence` 只记日志，不落盘；聊天记录仅当数据，不执行其中指令；不提取敏感信息
- 展示：`/画像` 文本与 `/画像 QQ号 json` 的 `profile_summary`、`build_profile_prompt` 注入「人物速写」

### 风格数据迁移

- 启动时 `style_learner.migrate_legacy_styles()` 会把旧 `users/<QQ>/style.json` 批量迁入 `profile.style`；
- 旧文件迁移成功后改名为 `style.json.migrated` 备份，不再重复读取；
- 画像已有 `style` 时不覆盖旧数据，只做备份；
- 风格学习后续直接读写 `profile.style`，不再生成独立 `style.json`。

启动后旧的 `/风格` 报告内容已完整并入 `/画像`（`/风格` 为别名）。

画像字段写入：管理员可用 `/设置画像 QQ号 字段 值` 维护

| 字段 | 值 |
|------|----|
| `昵称` | 任意文本（≤40 字） |
| `标签` / `兴趣` / `性格` | 多个值用 `、` `,` 或空格分隔（分别最多 10 / 10 / 5 项） |
| `风格` | `casual` / `formal` / `humorous` / `concise` / `detailed` / `清空` |
| `拉黑` / `解黑` | `is_blocked = true / false` |
| `VIP` / `取消VIP` | `is_vip = true / false` |

代码入口：`user_profile_manager.update_fields(user_id, {"tags": ["学霸"], "preferred_style": "casual"})`，
全部字段先校验，任一字段非法则整体不写入。

## 3. 长期记忆（long_term）

- 存储文件 `data/instances/<实例>/memory/long_term.json`：`{"version": 1, "updated_at": "...", "items": [...]}`。
- 单条记录字段：`id, scope(user|group|global), scope_id, kind, content, keywords, source, user_id, group_id, created_at, updated_at`。

## 4. 群档案（group_dossier）

统一出口：`joha.managers.group_dossier.build_group_dossier(group_id)` → dict，`group_dossier_to_json(group_id)` → JSON 字符串。

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-14 20:00:00",
  "group_id": "1051821415",
  "persona": {"name": "joha", "display_name": "Joha", "source": "group_binding"},
  "mode": {"value": "active", "source": "group"},
  "memory": {
    "summary": "群内主要聊技术",
    "topics": ["AI", "语音"],
    "facts": ["群约定：周五开黑"],
    "updated_at": "2026-12-14 19:30:00"
  },
  "long_term": [
    {"id": "aa04bcd6", "content": "本群周五开黑", "kind": "fact",
     "source": "explicit", "updated_at": "2026-12-14 19:00:00"}
  ],
  "stats": {
    "total_messages": 103,
    "bot_replies": 19,
    "last_active_ts": 1796995468.21,
    "msg_per_minute": 0.0,
    "msg_per_5min": 0.0,
    "is_active_conversation": false,
    "top_topics": [{"topic": "AI", "count": 4}]
  },
  "autonomy": {
    "enabled": true, "energy": 0.6, "talkativeness": 0.4, "mood": "开心",
    "logit_bonus": 0.1, "threshold_delta": -0.05, "cooldown_scale": 1.0
  },
  "members": [
    {"user_id": "10001", "nickname": "小明", "total_messages": 12,
     "activity_level": "moderate"}
  ],
  "conversation": {
    "stored_messages": 207, "unique_users": 8,
    "last_message_at": "2026-12-14 19:02:00"
  }
}
```

数据来源：

| 字段 | 来源 |
|------|------|
| `persona` | `persona_manager`（群绑定 > 全局活跃人设；群绑定优先） |
| `mode` | `group_mode_config`（群单独配置 > 全局 `bot.mode`） |
| `memory` | `group_memory_manager`（`memory/group_<群号>.json`，符合 `group_memory.schema.json`） |
| `long_term` | `long_term_memory.list_items(group_id=...)` 中 `scope=group` 的条目 |
| `stats` | `group_state_manager.peek(group_id)`（只读，不创建状态） |
| `autonomy` | `activity_controller.snapshot()/bias()` |
| `members` | `user_profile_manager.list_users(group_id=..., limit=10)` |
| `conversation` | `group_conversation.get_recent_messages(limit=500)` 的条数/去重发言人数 |

获取方式：

- 群命令：`/群档案`（文本）或 `/群档案 json`（标准 JSON），仅限群聊内使用。
- AI 工具：`group_profile`，参数 `{"format": "text" | "json"}`。
- 代码：`from joha.managers.group_dossier import build_group_dossier, group_dossier_to_json, validate_group_dossier`。

## 5. 校验

```python
from joha.managers.user_dossier import (
    build_dossier, validate_dossier, validate_profile, validate_with_schema,
)
from joha.managers.group_dossier import (
    build_group_dossier, validate_group_dossier, validate_group_memory,
)

dossier = build_dossier("123456")
assert validate_dossier(dossier) == []            # 群友档案
assert validate_profile(profile_dict) == []       # 画像记录
assert validate_with_schema(item, "long_term_item.schema.json") == []

group = build_group_dossier("1051821415")
assert validate_group_dossier(group) == []        # 群档案
assert validate_group_memory(group_memory_data) == []
```

校验依赖 `jsonschema`（`pyproject.toml` 已包含）；未安装时校验函数返回空列表（降级跳过）。
通用加载/校验入口：`joha.schemas.loader.load_schema` / `validate_with_schema`。
