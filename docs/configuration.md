# 配置参考

> 运行时配置统一放在项目根目录 `config/`（独立于 `joha` 包，整个目录已被 `.gitignore` 忽略）。
> 配置管理代码仍在 `joha/config/`。

## 配置文件的拆分

`config.json` 只保留 LLM 核心配置（`chat-llm` / `vl-llm`），其余功能段各自独立成文件：

| 文件 | 内容 |
|------|------|
| `config/config.json` | LLM 核心：`chat-llm`、`vl-llm` |
| `config/message_queue.json` | 消息队列合并（`enabled`、`merge_window`、`llm` 等） |
| `config/message_split.json` | 智能分句与打字延迟 |
| `config/profile_refresh.json` | 画像后台整理节流参数 |
| `config/bot.json` | 机器人全局模式（`mode`） |

独立文件的内容**就是该段本身**，不再套一层 key，例如 `config/bot.json`：

```json
{
  "mode": "active"
}
```

读取时由 `ConfigManager` 合并成同一棵配置树，代码里的点号路径（如 `config.get("bot.mode")`）保持不变；
写入时按段归属分别落盘，不会把拆分段落写回 `config.json`。

兼容旧布局：某个独立文件不存在时，仍从 `config.json` 读取同名段，无需一次性迁移。

## AI 提供商配置

编辑 `config/config.json`，至少配置一个 `chat-llm` 的 provider：

```json
{
  "chat-llm": {
    "providers": [
      {
        "name": "deepseek",
        "api_key": "${JOHA_DEEPSEEK_API_KEY}",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat"
      }
    ]
  }
}
```

支持三路独立配置：`chat-llm`（对话）、`intent-llm`（意图识别）、`vision-llm`（视觉理解）。

### 密钥通过环境变量注入

`config.json` 支持 `${VAR}` 占位符，**读取时**才展开，因此文件里不再出现明文密钥：

- `${JOHA_DEEPSEEK_API_KEY}` — 变量未设置时为空（该 provider 会被跳过并告警）
- `${JOHA_SUAKNB_API_KEY:-666}` — 变量未设置时使用默认值 `666`

真实密钥写在项目根目录 `.env`（`KEY=VALUE` 每行一条，`#` 开头为注释），启动时自动加载；该文件已被 `.gitignore` 忽略，**不要提交**。系统环境变量优先：已存在的同名变量不会被 `.env` 覆盖。

```text
# .env 内容形式（此处为格式示意，实际值请填自己的）
JOHA_DEEPSEEK_API_KEY=sk-xxxx
```

## OneBot 连接配置

`config/connection.yaml` 顶层 `adapter` 字段选择后端（`napcat` / `snowluma`），并读取对应分节：

```yaml
adapter: snowluma

napcat:
  ws_uri: "ws://localhost:3002"
  ws_token: ""

snowluma:
  ws_uri: "ws://localhost:3001"
  ws_token: ""
```

> `start_all.bat` 仅启动 Joha，不会拉起后端；请先自行启动并登录 OneBot 后端。

### 多实例（同后端多账号）

同一个后端可以配置多个实例（例如多个 SnowLuma 账号），**同一时刻只连接其中一个**，可用命令切换：

```yaml
snowluma:
  active_instance: main      # 当前连接的实例（切换命令会自动改写并持久化）
  instances:
    main:
      label: 主号
      ws_uri: ws://localhost:3001
      ws_token: "xxx"
      bt_uin: '1000000000'   # 可选：该实例的机器人 QQ 号（示例为占位）
      persona: joha          # 可选：该账号默认人设（切换实例时自动生效）
    second:
      label: 小号
      ws_uri: ws://localhost:3011
      ws_token: "yyy"
      bt_uin: '1234567890'
      persona: rqh
```

切换方式（管理员）：

- `/实例` — 列出全部实例，`✅` 标记当前连接
- `/切换实例 <名称>` — 断开当前连接、连到目标实例；失败会自动回滚到原实例；成功后自动重启以加载该账号的独立数据

> 切换会改写 `active_instance` 并保存到 `connection.yaml`，随后自动重启，新进程按新实例加载独立数据目录。
> 未配置 `instances` 时保持旧的单实例写法（读取 `ws_uri` / `ws_token`），完全兼容。

### 人设按账号分组

**人设与业务数据按账号分组，运行支撑全局共享**：

| 按账号分组（隔离） | 全局共享（框架能力） |
|---|---|
| 活跃人设（`_instance_persona`） | 工具注册表 / Tool 调用 |
| 群人设绑定（`_instance_bindings`） | Token 记账 / 决策引擎代码 |
| 群记忆、历史、用户画像、风格学习 | 日志、凭证、工具产出 |
| 群模式、冷却、群状态、群聊记录 | |

```json
{
  "_active": "joha",
  "_bindings": { "1097592789": "joha" },
  "_instance_persona":  { "main": "joha", "ruqiehou": "rqh" },
  "_instance_bindings": {
    "main":     { "1057020972": "lami" },
    "ruqiehou": { "1057020972": "rqh2" }
  }
}
```

行为说明：

1. **活跃人设**：切换账号时，先把旧账号当前人设写回 `_instance_persona`，再恢复新账号记录的人设；无记录时用实例配置里的 `persona`，再没有则保持不变。
2. **群绑定**：同一群号在不同账号下可以绑不同人设（上例中群 `1057020972` 在 `main` 用 `lami`、在 `ruqiehou` 用 `rqh2`）。未绑定的群回退到该账号的活跃人设。
3. **单实例兼容**：`_bindings` 作为全局基线，未启用多实例时直接用；启用后以 `_instance_bindings` 为准（`main` 会继承一份全局基线）。
4. **数据隔离**：每个账号拥有独立的业务数据目录，见下方「数据按账号隔离」。

绑定与查看：

- `/绑定人设 <人设名>` — 给本群绑定（写入**当前账号**的绑定）
- `/绑定人设 <群号> <人设名>` — 给指定群绑定
- `/绑定人设 <人设名> 解绑` 或 `/绑定人设 <群号> 解绑` — 解除绑定
- `/人设绑定 [实例名]` — 查看某实例的全部群绑定（缺省当前实例）

### 数据按账号隔离

多实例模式下，业务数据按账号拆分，互不可见：

```
data/
├── instances/
│   ├── main/          # main 账号：config/ state/ users/ conversations/ memory/ legacy/
│   └── ruqiehou/      # ruqiehou 账号：同上，完全独立
├── system/            # 共享：账号凭证（qoder auth）
├── logs/              # 共享：运行日志
└── output/            # 共享：工具产出（截图/沙箱）
```

- **隔离目录**：`config`（人设、群模式、用户画像）、`state`（群状态、冷却）、`users`（历史、风格）、`conversations`（群聊记录）、`memory`（群记忆）、`legacy`。
- **共享目录**：`system`、`logs`、`output` 保持跨账号共用。
- **生效机制**：实例名在进程启动时从 `connection.yaml` 的 `active_instance` 解析（可用环境变量 `JOHA_INSTANCE` 覆盖）。切换实例后进程会自动重启，以加载新账号的独立数据目录。
- **数据迁移**：首次启用多实例时，`data/` 根下的业务目录会自动迁入当前实例目录（只移动、不删除）。若此前单实例数据属于某个特定账号，请先确认 `active_instance` 指向该账号再启动。

> 未配置多实例（无 `instances`）时，业务数据沿用 `data/` 根，行为与旧版一致。

## 人设与群模式

- 人设注册表：`config/persona_registry.json`（人设元信息、群绑定、活跃人设，跨实例共享）
- 人设正文：`config/personas/<实例>/<id>.json`，支持两种结构：
  - 分段式（推荐）：`{"id": ..., "display_name": ..., "opening": ..., "sections": [{"title": ..., "content": ...}], "closing": ...}`，读取时渲染为 `opening + 【标题】正文 + closing`
  - 整段式（兼容）：`{"id": ..., "display_name": ..., "prompt": ...}`
- 群组模式：`data/instances/<账号>/config/group_modes.json`
- 位置：人设注册表在根 `config/persona_registry.json`；正文按实例分目录放在 `config/personas/<实例>/<id>.json`。

## 决策引擎参数

- 配置文件：`config/reply_decision.json`
- 包含：权重、阈值、意图规则、冷却参数、自主活跃度

### 自主活跃度（`activity` 节）

让 LLM 周期性「感知」群聊态势，把结果换算成运行时软参数（`joha/decision/activity.py`）：

| 字段 | 默认 | 说明 |
|------|------|------|
| `enabled` | `true` | 总开关；关闭后完全按固定参数决策 |
| `provider_name` | `active` | 评估用哪个对话 Provider，`active` 表示跟随当前模型 |
| `sample_size` | `15` | 累计多少条群消息触发一次评估 |
| `min_interval_sec` | `240` | 两次评估的最小间隔 |
| `history_lines` | `12` | 评估时喂给 LLM 的最近对话行数 |
| `baseline` | `0.5` | 中性基线，等于基线时对决策零影响 |
| `decay_tau_sec` | `900` | 向基线回归的时间常数（情绪不会长期漂着） |
| `max_step` | `0.15` | 单次评估允许的最大变化幅度（防突变） |
| `logit_scale` | `1.2` | 插话欲换算成回复概率 logit 的增益 |
| `threshold_scale` | `0.2` | 精力换算成决策阈值偏移的幅度 |
| `cooldown_scale` | `0.6` | 精力对冷却惩罚的缩放强度 |
| `min` / `max` | `0.15` / `0.95` | 活跃度上下限 |
| `timeout_sec` | `12` | 单次评估超时，超时按失败退避 |

运行状态：`data/instances/<账号>/state/activity.json`（每群的 energy / talkativeness / 心情 / 评估次数）。
只影响 `active`（主动）模式的群；被动模式、私聊、敏感词与停止词拦截均在活跃度之前生效。
群内 `/活跃度` 可查看，管理员可用 `/活跃度 0-1`、`/活跃度 auto`、`/活跃度 off`、`/活跃度 重置` 干预。

## 关键配置速览

| 文件 | 用途 |
|------|------|
| `config/config.json` | AI Provider / LLM 核心配置（`chat-llm`、`vl-llm`） |
| `config/message_queue.json` | 消息队列合并参数 |
| `config/message_split.json` | 智能分句与打字延迟 |
| `config/profile_refresh.json` | 画像后台整理节流参数 |
| `config/bot.json` | 机器人全局模式 |
| `config/tool_config.json` | 工具开关、工具选择策略 |
| `config/connection.yaml` | OneBot 后端（NapCat / SnowLuma）WebSocket 地址、Token、自动启动 |
| `config/admin_config.json` | 管理员列表 |
| `config/persona_registry.json` | 人设注册表（元信息 + 群绑定，跨实例共享） |
| `config/private_chat.json` | 私聊白名单（`enabled` + `users`，改文件即时生效） |
| `config/personas/<实例>/<id>.json` | 单个自定义人设正文（按实例分目录） |
| `config/reply_decision.json` | 决策引擎参数 |
| `config/github.json` | GitHub 工具群配置（token、active_repos、review_mode 等，模板见 `config.example/github.json`） |
| `data/instances/<账号>/config/group_modes.json` | 群组模式 |
| `data/instances/<账号>/config/user_profiles.json` | 用户画像 |
