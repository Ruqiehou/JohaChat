# Joha 系统架构设计文档

## 1. 架构总览

Joha 采用**分层 + 事件驱动**的架构设计，从上到下分为：

```
┌─────────────────────────────────────────────┐
│        消息平台层 (NapCat / SnowLuma)         │  ← OneBot 协议 / WebSocket
├─────────────────────────────────────────────┤
│           适配层 (joha.adapter)              │  ← transport / protocol / core
├─────────────────────────────────────────────┤
│           引擎层 (joha.engine)               │  ← 业务编排：学习 → 决策 → 生成
├─────────────────────────────────────────────┤
│           消息层 (joha.messaging)            │  ← 上下文组装、队列合并、后处理
├─────────────────────────────────────────────┤
│           命令层 (joha.commands)             │  ← 斜杠命令解析与路由
├─────────────────────────────────────────────┤
│           运行时 (joha.runtime)              │  ← 上下文、工具注册、热重载
├─────────────────────────────────────────────┤
│           决策层 (joha.decision)             │  ← 回复概率计算、意图分类
├─────────────────────────────────────────────┤
│           AI 驱动层 (joha.ai)                │  ← LLM 调用、多 Provider 管理
├─────────────────────────────────────────────┤
│           管理层 (joha.managers)             │  ← 人设、风格、历史、画像、记忆
├─────────────────────────────────────────────┤
│           工具层 (joha.tools)                │  ← 搜索、网页抓取
├─────────────────────────────────────────────┤
│           基础设施 (joha.config)             │  ← 配置、日志、缓存、路径
└─────────────────────────────────────────────┘
```

### 工具调度流程

用户消息流经 适配层 → 编排层 时，斜杠命令被 commands.py 截获并路由至 ToolRegistry：

```
用户: /search Python
  → MessageHandler 提取文本
  → CommandHandler 识别 /search
  → tool_registry.call_tool("search", {"query": "Python"})
      ├─ 加载 joha/tools/search/ 下的工具定义并校验参数
      ├─ 调用 search/tool.py: execute(query="Python")
      └─ 返回结果 → 发送到群
```

### MCP 风格调用（AI 自主调用）

```python
from joha.runtime.tool_registry import tool_registry

tool_registry.auto_discover()

# 命名参数调用（参数按 JSON Schema 自动校验）
result = tool_registry.call_tool("search", {
    "query": "今天天气",
    "num_results": 3
})

# 获取所有工具的 MCP schema
tools_schema = tool_registry.list_tools()
```

---

## 2. 各层职责

### 2.1 适配层 (joha.adapter)

负责与外部消息平台（NapCat / SnowLuma 等 OneBot 后端）建立和维护连接，内部按职责拆分为传输层与协议层：

| 子层 | 文件 | 职责 |
|------|------|------|
| 入口 | `onebot_adapter.py` | `OneBotAdapter`：连接生命周期、事件注册与路由 |
| 后端注册 | `backends.py` | `BackendSpec` / `BACKENDS`：NapCat / SnowLuma 元信息 |
| 配置 | `adapter_config.py` | `connection.yaml` 读取、后端选择、日志初始化 |
| 传输层 | `transport/client.py` | `OneBotClient`：WebSocket 连接管理、消息收发、通用 `call_api()` |
| 传输层 | `transport/connection.py` | 连接、收发循环、echo 回调与重连 |
| 传输层 | `transport/api.py` | `BotAPI`：OneBot 协议 API 的高层封装 |
| 传输层 | `transport/api_methods.py` | 具体 send/get/set API 实现 |
| 协议层 | `protocol/events.py` | 群消息、私聊、通知、请求等事件数据模型 |
| 协议层 | `protocol/interfaces.py` | 协议接口与消息段类型 |
| 协议层 | `protocol/event_bus.py` / `event_dispatcher.py` | 内部事件总线与分发器 |
| 协议层 | `protocol/emoji_map.py` | QQ 表情 ID 与文字映射 |
| 消息段 | `transport/segment.py` | `MessageSegment` 消息段构建器 |
| 连接配置 | `config/connection.yaml` | WebSocket 地址、Token 等 |

**关键类：**
- `OneBotAdapter`: 入口类，负责事件注册（装饰器模式）和生命周期管理
- `OneBotClient`: 底层 WebSocket 连接管理（纯传输层，不感知协议语义）
- `GroupMessageEvent`: 群消息事件模型
- `BotAPI`: OneBot 协议 API 封装

### 2.2 引擎层 (joha.engine)、消息层 (joha.messaging)、命令层 (joha.commands)、运行时 (joha.runtime)

参照 Joha 架构，原 `joha.core` 拆分如下：

**engine/** — 业务编排：

| 模块 | 文件 | 职责 |
|------|------|------|
| 消息处理器 | `message_handler.py` | 消息接收、@/回复检测、命令处理、队列合并、发送回复 |
| 业务服务 | `service.py` | 核心编排：学习 → 决策 → 生成的完整流水线 |
| 私聊服务 | `private_chat.py` | 白名单私聊，命令优先于 AI 对话 |
| 队列定时器 | `queue_processor.py` | 处理过期合并队列 |
| 学习服务 | `learning_service.py` | 历史、风格、画像写入 |

**messaging/** — 消息组装与队列：

| 模块 | 文件 | 职责 |
|------|------|------|
| 消息构建器 | `message_builder.py` | LLM 上下文组装（人设、历史、记忆、工具） |
| 消息队列 | `message_queue/`（manager + models） | 短时间多条消息合并，减少冗余回复 |
| 智能分句 | `splitter.py` | 把整段回复拆成多条依次发送，模拟真人连发 |
| 消息管线 | `pipeline.py` | Stage 编排（学习 → 决策 → 视觉 → 生成 → 发送） |
| 视觉服务 | `vision_service.py` | 图片转文字描述 |
| 图片工具 | `image_utils.py` | 图片格式转换与处理 |

**commands/** — 命令路由：

| 模块 | 文件 | 职责 |
|------|------|------|
| 命令注册表 | `command_registry.py` | 命令注册、别名、群作用域与私聊路由 |
| 命令处理 | `commands.py` | 斜杠命令解析与自然语言别名归一化 |
| 命令集 | `commands_admin.py` / `commands_user.py` / `commands_persona.py` / `commands_model.py` | 管理 / 用户 / 人设 / 模型命令 |

**runtime/** — 运行时状态：

| 模块 | 文件 | 职责 |
|------|------|------|
| 运行时上下文 | `runtime_context.py` | 全局运行时状态（bot_uin、AppContext） |
| 工具注册 | `tool_registry.py` | 工具自动发现、注册与调度 |
| 热重载 | `hot_reload.py` | 开发时模块热重载 |
| 自检 | `startup_check.py` | 启动配置与连接检查 |

### 2.3 决策层 (joha.decision)

Joha 的核心亮点，负责判断机器人在什么场景下应该回复。

| 模块 | 文件 | 职责 |
|------|------|------|
| 决策引擎 | `decision_engine.py` | 总分架构的"总"，编排各子模块，入口 `process()` |
| 回复决策 | `reply_decision.py` | Logit 累加 + Sigmoid 归一化计算回复概率（含配置懒加载） |
| 意图分类 | `reply_decision.py` 内置规则 | 关键词/正则意图识别（chat / question 等），无独立文件 |
| 群组状态 | `group_state.py` | 群活跃度追踪、消息频率统计、认可率 |
| 自主活跃度 | `activity.py` | LLM 感知群况，自主调节 energy / talkativeness |
| 冷却管理 | `cooldown.py` | 防刷屏，限制短时间连续回复（群级 + 用户级） |

### 2.4 AI 驱动层 (joha.ai)

负责与各种 LLM API 交互，支持多 Provider 动态切换。

| 模块 | 文件 | 职责 |
|------|------|------|
| AI 客户端 | `clients.py` | OpenAI 协议兼容的 API 调用封装 |
| Provider 管理 | `providers.py` | 多 Provider 注册、切换（按 role 区分） |
| 回复生成器 | `generator.py` | 基于上下文的回复生成逻辑，手动切换 Provider |

### 2.5 管理层 (joha.managers)

负责各类数据的持久化与管理。

| 模块 | 文件 | 职责 |
|------|------|------|
| 人设管理 | `persona_manager.py` | 多维度人设参数管理、多人设增删改查、群绑定 |
| 风格学习 | `style_learner.py` | 自动学习群成员说话风格 |
| 历史记录 | `history_manager.py` | 聊天记录的增删查（只存用户消息） |
| 群对话记忆 | `group_conversation.py` | 群短时对话上下文 |
| 群长期记忆 | `group_memory.py` | 群跨会话长期记忆 |
| 用户画像 | `user_profile.py` | 用户偏好和聊天习惯持久化 |
| 画像整理 | `profile_refresher.py` | LLM 后台提炼人物速写/兴趣/性格/标签（按群节流） |
| 群友档案 | `user_dossier.py` | 标准个人档案：画像 + 长期记忆 + 聊天风格 |
| 群档案 | `group_dossier.py` | 标准群档案：群记忆 + 群长期记忆 + 模式 + 人设 + 状态 + 成员 |
| 管理员系统 | `admin.py` | 权限分级、管理员增删查 |

### 2.6 工具层 (joha.tools)

> 每个工具子目录是一个「工具群」，可导出任意多个 `Tool`；`tool.json` 已由代码内 schema 取代。

| 模块 | 文件 | 职责 |
|------|------|------|
| ToolRegistry 中台 | `joha.runtime.tool_registry` | 自动发现工具模块；提供 `dispatch()` / `dispatch_tool()` / `list_tools()` |
| 工具定义 | `joha/tools/base.py` | `Tool` / `ToolResult` / `ToolPolicy` / `ToolContext` |
| 工具执行 | `joha/tools/executor.py` | 统一执行器（超时、线程池、结果归一化） |
| 网络搜索 | `tools/search/` | 无头浏览器搜索（Bing/百度/DuckDuckGo）+ AI 总结 |
| 网页抓取 | `tools/webpage/` | URL 验证 + 内容抓取与清理 |
| 群聊分析 | `tools/analysis/` | 词云、群总结（长文本合并转发） |
| 群友档案 | `tools/user_profile/` | 按 QQ 号/昵称查询用户画像与长期记忆（只读） |
| 群档案 | `tools/group_profile/` | 读取本群标准档案：群记忆、模式、人设、状态、成员（只读） |
| QQ 消息页 | `tools/qq_web/` | 本地 `127.0.0.1:12345` 收发页，实时消息与发送/历史均走 SnowLuma |
| 其他 | `tools/checkin`、`mail`、`qoder`、`screenshot`、`file_sender`、`self`、`token_stats`、`workspace` | 签到、邮件、编程助手、截图、文件、自省、用量、工作区 |

### 2.7 基础设施 (joha.config)

扁平结构，所有模块直接在 `config/` 下。

| 模块 | 文件 | 职责 |
|------|------|------|
| 配置管理器 | `config_manager.py` | JSON 配置 + 多 Provider 管理 |
| 群组模式 | `managers/group_mode.py` | 逐群的 active/passive 模式持久化 |
| 日志系统 | `logger.py` | 多级别日志、文件轮转、预定义记录器 |
| 路径定义 | `paths.py` | 存储路径集中定义、运行时自动创建目录 |
| 环境变量 | `envfile.py` | 零依赖 `.env` 加载 |

---

## 3. 数据流向

```
NapCatQQ / SnowLuma ──WebSocket──→ OneBotClient (传输层)
                        ↓ 消息回调
                        OneBotAdapter (事件路由)
                        ↓
                        MessageHandler
                        ↓
            MessageEngine.process_message()
                    │
        ┌───────────┼───────────┐
        ↓           ↓           ↓
   LearningService  DecisionPipeline  GroupState
        │           │           │
        └───────────┴───────────┘
                    ↓
            MessageBuilder
                    ↓
                AIBot / Generator
                    ↓
            BotAPI.send_group_message()
                    ↓
            NapCatQQ / SnowLuma ──→ 群聊
```

---

## 4. 存储结构（data/）

数据存储统一在 `data/` 目录（由 `joha.config.paths` 集中定义），运行时自动创建。多实例模式下业务数据按账号隔离到 `data/instances/<实例名>/`，`logs/system/output` 保持共享：

```
data/
├── logs/                   # 运行日志（共享）
├── system/                 # 凭证（共享）
├── output/                 # 工具产出（共享）
└── instances/<实例名>/
    ├── config/             # 群组模式、用户画像
    ├── state/              # 群组状态、冷却状态
    ├── users/              # 用户资产
    ├── conversations/      # 群对话记忆
    ├── memory/             # 群长期记忆（group_memory + long_term.json）
    └── legacy/             # 旧版 history / styles 迁移来源
```

人设数据不在 `data/` 下，而在项目根 `config/personas/<实例>/<id>.json`（注册表 `config/persona_registry.json`）。运行时配置统一放根 `config/`，代码包只读。
