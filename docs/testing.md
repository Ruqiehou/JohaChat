# 测试体系

## 测试概览

| 指标 | 数值 |
|------|------|
| 测试框架 | pytest + pytest-asyncio |
| 测试总数 | 90 |
| 通过率 | 100% |
| 测试文件数 | 16 |

## 测试目录

```
tests/
├── conftest.py                # 全局 fixtures（事件循环、模块隔离）
├── pytest.ini                 # pytest 配置（asyncio_mode / sys.path）
├── test_ai_bot.py             # AI Bot、Provider 回退、重试逻辑
├── test_activity.py           # 自主活跃度（平滑、衰减、pin/off、决策接线）
├── test_decision_engine.py    # 决策流水线、回复概率、意图识别
├── test_group_mode.py         # 群组模式管理
├── test_history_manager.py    # 历史记录读写、存储统计
├── test_message_handler.py    # 消息解析（文本/图片/@/回复）
├── test_message_queue.py      # 消息队列、合并逻辑、快速路径
├── test_message_splitter.py   # 智能分句、断句约束、延迟计算
├── test_history_backfill.py   # 冷启动历史回填
├── test_forward_message.py    # 合并转发、失败回退
├── test_private_command.py    # 私聊命令通道、群作用域拒绝
├── test_tool_groups.py        # 工具群归组、可用性收紧
├── test_persona_manager.py    # 人设创建/切换/绑定/查询
├── test_run_qq.py             # 启动流程、全局对象初始化
├── test_service.py            # service.process_message() 编排
├── test_style_learner.py      # 风格学习、特征分析
├── test_tools_search.py       # 搜索工具、AI 总结、ToolRegistry 集成
└── test_user_profile.py       # 用户画像、活跃度、情感历史
```

## 运行测试

```bash
# 全量测试
python -m pytest tests/ -v

# 快速运行
python -m pytest tests/ -q

# 运行指定文件
python -m pytest tests/test_decision_engine.py -v

# 运行指定测试类/方法
python -m pytest tests/test_decision_engine.py::TestReplyDecisionModel -v
python -m pytest tests/test_decision_engine.py::TestReplyDecisionModel::test_evaluate_reply_at_bot -v
```

## 测试覆盖范围

### 决策引擎 (`test_decision_engine.py`)

- 决策流水线初始化与统计
- 模式检查（active / passive / unrestricted）
- `@bot` 与回复机器人概率提升
- `force_reply` 在 passive 模式下的行为
- 停止词识别（intent=stop）
- 问题意图检测
- 私聊与群聊概率对比
- 无判定模式直接回复
- 回复决策模型（Logit + Sigmoid）
- `MessageContext` 构建

### 自主活跃度 (`test_activity.py`)

- 零影响基线：中性状态不改变概率与阈值
- 平滑与边界：单步幅度限制、区间钳制、向基线时间衰减
- 人工干预：pin / auto / off / 重置
- LLM 响应鲁棒解析（代码块包裹、越界数值、非 JSON）
- 决策接线：高活跃抬高概率并下移阈值、低活跃反之、私聊与被动模式不受影响
- 落盘持久化

### 消息队列 (`test_message_queue.py`)

- `QueuedMessage` / `MergedMessage` 数据类
- 快速路径（@bot / 回复机器人跳过合并）
- 图片消息携带
- 不同群组隔离
- 消息合并与去重
- 合并上下文注入

### 历史管理 (`test_history_manager.py`)

- 添加消息（学习端 / 回复端）
- 获取最近历史
- 清除历史记录
- 不同用户隔离
- 存储统计

### 人设管理 (`test_persona_manager.py`)

- 获取默认人设
- 人设列表查询
- 切换全局人设
- 绑定群组人设

### 风格学习 (`test_style_learner.py`)

- 分析消息风格特征
- 生成模仿风格
- 风格报告查询
- 清除风格数据

### 用户画像 (`test_user_profile.py`)

- 用户统计信息
- 活跃度追踪
- 情感历史分析
- TOP 用户排行

### 群组模式 (`test_group_mode.py`)

- 群组模式配置
- 模式切换
- 全局/本群模式管理

### AI Bot (`test_ai_bot.py`)

- Bot 初始化
- 多 Provider 调用
- 失败自动回退
- 重试逻辑

### 搜索工具 (`test_tools_search.py`)

- 工具元信息
- API 模式搜索
- 浏览器模式搜索
- AI 智能总结
- ToolRegistry 集成

### 消息处理 (`test_message_handler.py`)

- 文本提取
- 图片识别
- @ 信息解析
- 回复引用提取

### 启动流程 (`test_run_qq.py`)

- 全局对象初始化
- 配置加载
- 模块注册

### 服务编排 (`test_service.py`)

- `process_message()` 完整流程
- 学习阶段
- 决策阶段
- 生成阶段
- 发送阶段

### 智能分句 (`test_message_splitter.py`)

- 规则断句不增删任何字符（含 URL / 行内代码保护）
- 短回复不拆分、空文本返回空列表
- `message_split.enabled=false` 时原样整段返回
- `max_segments` 上限生效
- 打字延迟按段长计算且受 `delay_cap` 裁剪

### 冷启动回填 (`test_history_backfill.py`)

- 本地无上下文时从协议端拉最近消息写入对话流
- 机器人自己的消息、空文本消息被跳过
- 本地已有上下文时不触发回填
- 每个群每进程只回填一次
- 协议端接口异常时静默跳过

### 合并转发 (`test_forward_message.py`)

- 长文本按行切块，生成多个转发节点
- 短文本单节点、空正文直接跳过
- Bot API 缺失 / 群号缺失时返回 False
- 协议端转发失败时回退普通发送（保留原总结内容）

### 私聊命令通道 (`test_private_command.py`)

- 命令回复按会话类型路由（群消息 / 私聊消息）
- `group_scoped` 命令在私聊被拒绝并私聊回执
- `admin_only` 命令对非管理员在私聊被拒绝
- `private_user_id` 透传到 `**kwargs` handler
- 管理员免白名单即可执行命令，且不再进入 AI 对话
- 非管理员且不在白名单的私聊消息被静默忽略

### 工具群与可用性 (`test_tool_groups.py`)

- 按 tools/ 子目录归组（`get_groups` / `get_by_group`）
- `enabled_tools` 白名单限制 `get_all_tools` 与调度
- 禁用工具 / 禁用分类在调度时返回"工具不可用"
- `requires_group_id` 工具在私聊返回"该工具仅限群聊使用。"
- 中文裸词别名仍可直接触发工具

## 测试设计原则

- **隔离性**：每个测试通过 `isolate_modules` fixture 清理 `sys.modules`，避免模块状态污染
- **Mock 策略**：对外部依赖（AI Provider、OneBot API、文件系统）使用 `MagicMock` / `AsyncMock` / `patch`
- **异步支持**：通过 `pytest-asyncio` 支持 async 测试
- **实际接口适配**：测试用例根据实际 API 调整，不强行假设接口签名
