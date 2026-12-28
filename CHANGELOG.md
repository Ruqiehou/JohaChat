# 更新日志

所有重要版本变更记录。

## v4.5.1 (2026-12-28)

> 从 Masu 5.2.x 按功能点搬迁：画像/档案体系、help/qq_web、搜索无头浏览器、
> 配置拆分、消息队列按群隔离、GitHub 工具群、群记忆按人设隔离。

### 画像与群档案

- 新增 `user_dossier` / `group_dossier` 标准 JSON 与 `schemas/`（loader + 6 个 JSON Schema）
- 风格数据并入用户画像：`style_learner` 改读写 `profile.style`，启动批量迁移旧 `style.json`
- 新增 `ProfileRefresher`：LLM 后台按群节流整理画像（人物速写/兴趣/性格/标签）
- 场景/记忆/群友档案注入上下文；回复前随机停顿、表情包改概率触发
- `/画像` 支持 QQ 号 / 昵称 / @；新增 `/群档案`、`/设置画像`；`user_profile` / `group_profile` 只读 AI 工具
- 明确用户自述（喜欢/讨厌/自称）顺手写入画像标签

### 工具与交互

- `/帮助` 改为简化目录；新增 `help` 工具集中管理公共/管理/工具帮助
- 新增 `qq_web` 工具：本地 QQ 消息收发页（`127.0.0.1:12345`，经 SnowLuma，仅管理员）
- 搜索工具改为全程无头浏览器（Bing → 百度 → DuckDuckGo，移除 ddgs/API 搜索）
- 新增 GitHub 工具群：`github` / `github_review` / `github_triage` / `github_fix`
- `ToolPolicy` 新增 `timeout_seconds`

### 工程与运维

- 主配置拆分：`config.json` 只留 LLM，`message_queue` / `message_split` / `profile_refresh` / `bot` 独立成文件
- 消息队列处理阶段按群隔离（同群串行、跨群并行）
- 群长期记忆按人设隔离，修复人设切换后旧身份残留
- 新增 `AGENTS.md` 版本号规则；测试规模 30 文件 / 177 例

### 决策系统

- **自主活跃度**：LLM 周期性感知群聊态势，自主调节 `energy` / `talkativeness`，换算成回复概率 logit 偏置、阈值偏移与冷却缩放；默认零影响，仅在主动模式群生效
- 新增 `/活跃度` 命令：查看本群状态；管理员可固定 0-1 数值、`auto` 恢复自主、`off` 关闭、`重置` 归零
- 新增状态文件 `data/instances/<实例>/state/activity.json`；`config/reply_decision.json` 与 `config.example/` 增加 `activity` 配置节
- `/群状态` 增加自主活跃度摘要
- 新增 `tests/test_activity.py`（16 例）

### 拟人化互动

- 未回复时按 20% 概率给原消息贴表情回应（QQ 表情 66=爱心），仅短情绪句、非 `@`/引用、`active` / `unrestricted` 群生效
- 新增 OneBot API：`set_msg_emoji_like`、`get_msg_emoji_likes`

---

## v4.5.0 (2026-12-11)

> 说明：仓库未保留 v3.8.0–v4.4.x 的发布标签，`joha.__version__` 于 2026-11-16 由 `3.7.0` 直接调整为 `4.5.0`。以下条目按 v3.7.0 之后的提交记录汇总，覆盖至 2026-12-11。

### OneBot 适配层

- **多后端支持**：新增后端注册表与配置抽象，可通过 `connection.yaml` 顶层 `adapter` 字段在 **NapCat**（默认 `ws://localhost:3002`）与 **SnowLuma**（默认 `ws://localhost:3001`）之间切换
- **适配层重构**：`joha/adapter/onebot_adapter.py` 统一连接生命周期、事件路由与装饰器注册；`transport/` 拆分为 `api.py`、`api_methods.py`、`connection.py`、`segment.py`
- **多实例**：支持同一后端下配置多个实例（`ws_uri` / `ws_token` / `bt_uin` / `persona`），可在运行时切换并在失败时自动回滚；切换成功后重启进程以加载该账号的隔离数据
- **连接能力**：正向 WebSocket、Token 鉴权、echo 回调、API 重试、断线重连、ping/pong 保活与性能统计
- **消息能力**：数组消息段、图文混排、引用回复、@、合并转发（`send_forward_msg` / `MessageSegment.node`）、撤回、戳一戳、骰子/猜拳、群签到、正在输入状态
- **启动检查**：`ensure_backend_ready()` 检查协议端 WebSocket；Windows 下可按配置自动拉起 NapCat，非 Windows 平台仅检测并提示手动启动

### 架构重构

- `joha.core` 拆分为 `engine`、`messaging`、`runtime`、`commands`、`managers` 等子包，并保留兼容转发层
- 新增消息处理管线 `pipeline/stages`、视觉服务、学习服务、队列处理、私聊对话等引擎模块
- 工具系统按子目录模块化，新增 `base.py` / `executor.py` 统一工具基类与执行器
- 命令模块拆分为 admin / model / persona / user 与统一注册表

### 配置与存储

- **运行时配置外置**：`config.json`、`admin_config.json`、`private_chat.json`、`reply_decision.json`、`connection.yaml` 与人设数据迁移至项目根 `config/`
- **脱敏模板**：新增 `config.example/`，供开源部署直接复制
- **存储隔离**：新增 `data/instances/<实例>/` 分区，`paths.py` 引入实例概念；新增 `envfile.py` 按需加载 `.env`
- **人设隔离**：人设正文按实例存放于 `config/personas/<实例>/<id>.json`，并支持旧版人设数据自动迁移
- **清理**：删除旧配置、旧人设文件与废弃模块；`johadata/`、`log/` 等运行时数据不再纳入版本控制

### 记忆系统

- 新增 `joha/memory/long_term.py`：作用域隔离、关键词召回、时间衰减、显式记忆提取
- 新增 `joha/memory/working_memory.py`：群聊窗口注意力与未接住提问
- 接入学习服务、消息构建器、运行时上下文与管理命令
- `/记忆` 新增「记住」子命令，清除/删除时同步操作长期条目；新增 10 个记忆相关测试

### 消息与回复

- **智能分句**：新增 `messaging/splitter.py`，LLM 断句 + 规则兜底，只切分不增删字符，指纹校验不一致自动回退；`delay_for()` 按段长计算打字延迟
- **分条发送**：群聊、过期队列、私聊三处发送路径接入分句器，首条引用、后续分条发送
- **冷启动回填**：首次遇到某群且本地无对话流时，从协议端拉取最近 20 条消息补齐上下文，每群每进程仅尝试一次
- **长文本合并转发**：群总结按行切成不超过 800 字的节点发送，失败自动回退普通发送，渲染移入线程池避免阻塞事件循环
- **回复决策**：优化消息队列合并窗口、用户信誉评分、群内机器人消息缓存与回复机器人判定；调整历史消息去重与工具描述注入
- **图片处理**：适配 SDK 消息段格式并转换为 data URL

### 工具系统

- 新增 `analysis`、`checkin`、`file_sender`、`mail`、`qoder`、`screenshot`、`search`、`self`、`token_stats`、`webpage`、`workspace` 等工具子模块
- 以代码内 schema 取代 `tool.json` 描述，统一工具注册与执行
- `Tool` 新增 `group` 字段，`ToolRegistry` 新增 `get_groups()` / `get_by_group()`
- `dispatch` / `dispatch_tool` 统一走工具启用校验：`enabled_tools` 白名单与分类禁用生效；`requires_group_id` 的工具在私聊返回「该工具仅限群聊使用」
- 保留中文裸词触发与中文别名行为

### 命令与人设

- **私聊命令通道**：管理员免白名单、指令优先于 AI 对话；命中注册表即执行，未注册的 `/` 命令走工具调度
- `CommandRegistry` 新增 `group_scoped` 元信息与 `reply()` 会话路由；群作用域命令在私聊直接拒绝
- `/本群启动`、`/本群关闭`、`/本群全开`、`/记忆`、`/绑定人设`、`/群状态` 标记为群作用域
- **绑定人设增强**：支持「群号 + 人设名」「仅人设名绑定本群」「查看本群当前人设」，并支持通过显示名匹配人设
- `PersonaManager` 支持按实例（账号）分组的人设记忆与恢复

### 运维与工程

- 新增 `pyproject.toml`、`start_all.bat` 与 `install_napcat.ps1`（支持自定义目录、版本、下载地址与强制覆盖）
- 更新 `requirements.txt`、`run.py`、`setup.py` 以适配新包结构；纳入 `res/` 静态资源
- 非 Windows 平台不再诱导启动 OneBot 后端；启动自检改用 `CONNECTION_FILE` 并增加平台提示
- 热重载不再忽略人设目录改动
- 清理已跟踪的日志与运行时数据，补充 `.gitignore` 规则

### 文档与测试

- 重构文档体系：新增 getting-started / user-guide / developer-guide / admin-guide / testing / tool-development / directory，同步更新架构、配置、部署、排错等既有文档
- 配置外置、人设路径、记忆模块、分句器、合并转发等文档同步更新
- 重组测试目录，补充多实例、数据隔离、路径、人设实例、管线、决策、消息队列模型等测试
- 新增分句器（7 例）、合并转发（7 例）、历史回填（5 例）、私聊命令（8 例）、工具分组（8 例）与记忆（10 例）测试

---

## v3.7.0 (2026-08-16)

### 结构修正（以代码为准）

- **adapter 迁回 `joha/` 下**: `adapter/` 由项目根目录迁回 `joha/adapter/`（传输层 transport / 协议层 protocol / 兼容导出层 core 的三层结构不变），所有导入路径统一为 `from joha.adapter import ...`
- **连接配置**: `connection.yaml` 路径为 `joha/adapter/connection.yaml`
- **新增测试**: 完整单元测试套件（group_conversation / history_manager / message_builder / message_queue / service），运行方式 `python -m pytest tests -q`

### 功能更新（2026-06 之后累积）

- **群聊双层记忆**: 新增 `managers/group_conversation.py`（短时群对话记忆，`johadata/conversations/`）与 `managers/group_memory.py`（长期记忆，`johadata/memory/`）
- **消息队列增强**: 过期消息定期清理（`message_queue_manager.process_expired()`）
- **多模态与存储**: 优化图片处理，存储操作增加线程安全保护
- **决策层重构**: 合并 `reply_config` 职责到 `reply_decision`；意图识别改为纯规则分类；决策引擎 `process()` 统一入口（`EngineResult` 输出）
- **人设系统**: 支持多人设管理（`/人设列表`、`/切换人设`、`/创建人设`、`/绑定人设`、`/删除人设`）

### 文档同步

- README / docs 全部按当前代码结构更新（adapter 路径、存储目录、命令表、API 参考等）

---

## v3.6.0 (2026-06-19)

### Adapter 传输层 / 协议层拆分

本次版本对 `adapter/` 进行职责拆分，将原 `adapter/kernel/` 拆分为传输层（transport）和协议层（protocol），新增兼容导出层（core）。

#### 新增：传输层 `adapter/transport/`
- **`NapCatClient`** 精简为纯传输层客户端，只负责 WebSocket 连接管理、消息收发循环和通用 `call_api()` 调用
- 剥离所有 OneBot 业务方法（`send_group_message`、`get_group_list` 等），传输层不感知协议语义
- 导出接口：`IClient`、`IConnectionEventListener`、`MessageSegmentType`

#### 新增：协议层 `adapter/protocol/`
- **`BotAPI`** 重构为直接调用 `client.call_api(action, params)`，不再依赖 NapCatClient 的便捷方法
- **`MessageSegment`** 从 NapCatClient 中独立为 `message_segment.py`，专注消息段构建
- 事件模型（`events.py`）、表情映射（`emoji_map.py`）、事件总线（`event_bus.py`）、事件分发器（`event_dispatcher.py`）全部迁入
- 导出接口：`IBotAPI`、`IEventDispatcher`

#### 新增：兼容导出层 `adapter/core/`
- `adapter/core/__init__.py` 统一 re-export transport + protocol 的所有公开类
- `adapter/core/client.py`、`adapter/core/events.py`、`adapter/core/interfaces.py` 提供子模块级兼容路径
- 旧的 `from adapter.core.xxx import Yyy` 导入路径全部可用，无需修改业务代码

#### 删除：`adapter/kernel/`
- 原 `adapter/kernel/` 目录已完全移除，代码分别迁入 `transport/` 和 `protocol/`

#### 版本号更新
- `adapter/__version__` 从 `3.5.0` 升至 `3.6.0`

### 文件变更清单

**新增**
- `adapter/transport/__init__.py` — 传输层入口
- `adapter/transport/client.py` — NapCatClient（纯传输层）
- `adapter/transport/interfaces.py` — 传输层接口定义
- `adapter/protocol/__init__.py` — 协议层入口
- `adapter/protocol/api.py` — BotAPI（协议层封装）
- `adapter/protocol/events.py` — 事件数据模型
- `adapter/protocol/event_bus.py` — 事件总线
- `adapter/protocol/event_dispatcher.py` — 事件分发器
- `adapter/protocol/interfaces.py` — 协议层接口定义
- `adapter/protocol/message_segment.py` — 消息段构建器
- `adapter/protocol/emoji_map.py` — QQ 表情映射
- `adapter/core/__init__.py` — 兼容导出层
- `adapter/core/client.py` — client 兼容重导出
- `adapter/core/events.py` — events 兼容重导出
- `adapter/core/interfaces.py` — interfaces 兼容重导出

**删除**
- `adapter/kernel/` — 旧内核目录（已拆分至 transport + protocol）

---

## v3.5.0 (2026-05-30)

### 架构重构

本次版本对项目进行了大规模的架构简化和命名规范化，提升了代码可读性和维护性。

#### 适配层（adapter）提级
- **`adapter/` 从 `joha/` 提升到项目根目录**，作为独立包，与 `joha/` 核心包平级
- 内部导入使用 `adapter.config`、`adapter.core` 等，外部导入从 `joha.adapter` 改为 `adapter`
- **移除 `adapter/config/` 子目录**，配置文件直接放在 `adapter/` 下，结构更扁平
- **移除 `napcat_launcher.py`**（自动拉起 NapCat），改为纯连接检测，用户需手动启动 NapCat
- **移除 `config.example.yaml`**，只保留 `connection.yaml` 作为唯一配置文件
- **`bot_client.py` 重命名为 `message_client.py`**，职责更清晰

#### 连接器职责分离
- **`NapCatClient`**（连接层）：专注于 WebSocket 连接管理、消息收发、API 调用
- **`MessageClient`**（封装层）：专注于事件路由、装饰器注册、生命周期管理
- 消息回调通过 `set_message_callback()` 注入，消除两层之间的重复定义

#### 核心层（core）扁平化
- 移除 `core/handlers/`、`core/builders/`、`core/utils/` 三个子目录
- 所有模块直接放在 `core/` 下，import 路径从 `joha.core.handlers.xxx` 简化为 `joha.core.xxx`

#### 命名规范化
| 旧名称 | 新名称 | 说明 |
|--------|--------|------|
| `AIBot` | `ChatEngine` | AI 对话引擎，更符合现代命名 |
| `ai_bot` / `get_ai_bot()` | `chat_engine` / `get_chat_engine()` | 全局实例和获取函数 |
| `BotClient` | `MessageClient` | 消息客户端，突出消息处理职责 |

#### 配置层（config）扁平化
- 移除 `config/managers/` 和 `config/infrastructure/` 子目录
- 所有模块直接放在 `config/` 下：`config_manager.py`、`group_mode_config.py`、`logger.py`、`cache.py`
- 导入路径从 `joha.config.managers.xxx` 简化为 `joha.config.xxx`

#### 历史记录简化
- 移除 `response` 字段，历史记录只保留用户消息
- 删除 `find_similar_response()` 方法
- `add_message()` 不再需要传入回复内容

#### 数据目录外提
- `joha/storage/` 提升到项目根目录 `storage/`（后续版本更名为 `johadata/`，见架构文档）
- 新增 `joha/config/paths.py` 集中定义所有存储路径
- 运行时通过 `ensure_storage_dirs()` 自动创建目录，无需手动初始化

#### IPv4/IPv6 兼容
- WebSocket 连接自动将 `localhost` 替换为 `127.0.0.1`，避免 IPv6 解析问题
- 配置示例和默认值统一使用 `127.0.0.1`

### 热重载
- 新增 `core/hot_reload.py`，基于 watchdog 监控 `joha/` 目录文件变化，支持开发时模块热重载

### 配置优先级
`run.py` 支持在代码中自定义连接配置，优先级：
1. 代码中设置的 `WS_URL` / `ACCESS_TOKEN` / `BOT_UIN`
2. `adapter/connection.yaml` 中的配置
3. 内置默认值

### 文件变更清单

**新增**
- `joha/config/paths.py` — 集中路径定义
- `joha/core/hot_reload.py` — 热重载模块
- `joha/adapter/config.py` — 配置管理（从子目录提升）
- `joha/adapter/connection.yaml` — 连接配置（从子目录提升）
- `joha/adapter/message_client.py` — 消息客户端（从 bot_client.py 重命名）
- `joha/core/service.py` — 消息处理服务（从 handlers/ 提升）
- `joha/core/message_handler.py` — 消息处理器（从 handlers/ 提升）
- `joha/core/commands.py` — 命令处理器（从 handlers/ 提升）
- `joha/core/message_builder.py` — 消息构建器（从 builders/ 提升）
- `joha/core/message_queue.py` — 消息队列（从 builders/ 提升）
- `CHANGELOG.md` — 更新日志

**删除**
- `joha/adapter/config/` — 配置子目录
- `joha/adapter/config.example.yaml` — 示例配置
- `joha/adapter/napcat_launcher.py` — NapCat 自动拉起
- `joha/adapter/bot_client.py` — 旧客户端文件
- `joha/core/handlers/` — 处理器子目录
- `joha/core/builders/` — 构建器子目录
- `joha/core/utils/` — 工具子目录
- `joha/config/managers/` — 配置管理器子目录
- `joha/config/infrastructure/` — 基础设施子目录
- `joha/storage/` — 旧存储目录（已迁移至根目录）
- `hot_reload.py` — 根目录旧热重载文件
