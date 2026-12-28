# 测试体系

## 测试概览

| 指标 | 数值 |
|------|------|
| 测试框架 | pytest + pytest-asyncio |
| 测试总数 | 177 |
| 通过率 | 100% |
| 测试文件数 | 30 |

## 测试目录

```
tests/
├── test_activity.py           # 自主活跃度
├── test_adapter_config.py     # 适配器配置与多实例
├── test_data_scope.py         # 数据隔离
├── test_decision.py           # 决策引擎
├── test_forward_message.py    # 合并转发、失败回退
├── test_group_dossier.py      # 群档案标准 JSON 与群记忆 Schema
├── test_help_tool.py          # 帮助目录与分类帮助
├── test_history_backfill.py   # 冷启动历史回填
├── test_humanize_prompt.py    # 活人感与画像上下文注入
├── test_long_term_memory.py   # 长期记忆
├── test_message_queue_isolation.py # 消息队列按群隔离与串行处理
├── test_message_queue_models.py # 消息队列模型
├── test_message_splitter.py   # 智能分句、断句约束、延迟计算
├── test_paths.py              # 路径解析
├── test_persona_commands.py   # 人设管理命令
├── test_persona_instance.py   # 人设按实例隔离
├── test_pipeline.py           # 消息管线
├── test_private_command.py    # 私聊命令通道、群作用域拒绝
├── test_profile_command_lookup.py # 画像命令目标解析（QQ号/昵称/@）
├── test_profile_refresher.py  # 画像后台整理
├── test_qq_web.py             # QQ 消息收发页工具
├── test_search_tool.py        # 搜索工具（浏览器渲染）
├── test_style_migration.py    # 风格数据迁移到用户画像
├── test_tool_groups.py        # 工具群归组、可用性收紧
├── test_user_dossier.py       # 群友档案标准 JSON 与 Schema
├── test_user_profile.py       # 用户画像 / 群友档案
├── test_version.py            # 版本一致性
└── test_working_memory.py     # 工作记忆
```

## 运行测试

```bash
# 全量测试
python -m pytest tests/ -v

# 快速运行
python -m pytest tests/ -q

# 运行指定文件
python -m pytest tests/test_decision.py -v

# 运行指定测试类/方法
python -m pytest tests/test_activity.py -v
python -m pytest tests/test_activity.py::test_high_activity_raises_probability_and_lowers_threshold -v
```

## 测试覆盖范围

### 自主活跃度 (`test_activity.py`)

- 零影响基线：中性状态不改变概率与阈值
- 平滑与边界：单步幅度限制、区间钳制、向基线时间衰减
- 人工干预：pin / auto / off / 重置
- LLM 响应鲁棒解析（代码块包裹、越界数值、非 JSON）
- 决策接线：高活跃抬高概率并下移阈值、低活跃反之、私聊与被动模式不受影响
- 落盘持久化

### 合并转发 (`test_forward_message.py`)

- 长文本按行切分为多个 node 节点
- 短文本单节点发送
- 空正文与缺少 API / 群号时安全返回
- 协议端不支持 `send_forward_msg` 时回退普通发送
- 群总结成功与失败路径

### 冷启动历史回填 (`test_history_backfill.py`)

- 首见群时拉取最近 20 条消息补齐上下文
- 本地已有对话流时跳过
- 每群每进程只回填一次
- 协议端异常静默跳过
- `raw_message` 与消息段文本提取

### 智能分句 (`test_message_splitter.py`)

- 规则断句不增删字符
- URL 与代码片段不被切断
- 短回复不拆分、关闭时原样返回
- `max_segments` 上限
- 空文本与打字延迟钳制

### 私聊命令通道 (`test_private_command.py`)

- 命令按群聊 / 私聊会话路由回复
- 群作用域命令在私聊被拒绝
- 管理员命令权限校验
- `private_user_id` 透传给处理器
- 私聊先执行命令、再走 AI

### 工具群归组 (`test_tool_groups.py`)

- 按 `tools/` 子目录归组
- 组内注册顺序
- `enabled_tools` 白名单
- 禁用工具 / 分类的调度拦截
- 群聊限定工具在私聊被拒绝
- `/` 前缀入口（裸词不再触发）

### 决策引擎 (`test_decision.py`)

- 决策流水线初始化与统计
- 模式检查（active / passive / unrestricted）
- `@bot` 与回复机器人概率提升
- 停止词识别（intent=stop）
- 问题意图检测
- 私聊与群聊概率对比
- 无判定模式直接回复
- 回复决策模型（Logit + Sigmoid）

### 消息队列按群隔离 (`test_message_queue_isolation.py`)

- 各群消息队列互不影响
- 同群批次串行、跨群并行：先提交的批次未完成时，后提交的同群批次不抢跑

### 消息管线 (`test_pipeline.py`)

- Stage 顺序与短路
- 消息上下文构建
- 异常不中断管线

### 画像与群友档案

- `test_user_dossier.py`：档案 / 画像 / 长期记忆 Schema 校验、构建与命令输出、工具 JSON 格式
- `test_group_dossier.py`：群档案 Schema、未知群无数据、群记忆文件校验
- `test_user_profile.py`：昵称观察与持久化、画像 prompt 注入、昵称标签、检索与列表
- `test_profile_command_lookup.py`：`/画像` 按 QQ 号 / 昵称 / @ 解析，重名返回候选
- `test_profile_refresher.py`：JSON 解析变体、合并消息按发言人归属、校验合并、按群节流

### 风格迁移 (`test_style_migration.py`)

- 风格写入 `profile.style`
- 旧 `style.json` 批量迁移与懒迁移
- 已有画像数据不被覆盖
- `/清除风格` 同步清空画像与旧文件

### 活人感上下文 (`test_humanize_prompt.py`)

- 场景 / 记忆 / 档案使用规则注入
- 相关群友画像注入
- 明确自述写入画像标签

### 人设管理命令 (`test_persona_commands.py`)

- 人设列表用法提示与绑定展示
- 群内默认显示本群生效人设
- 带空格显示名切换并持久化实例人设
- 按显示名绑定与解绑

### 工具

- `test_help_tool.py`：帮助总览与三类分区、管理帮助权限校验、无斜杠前缀归一
- `test_search_tool.py`：引擎全为浏览器渲染、跳转链接还原、参数校验与钳制、引擎回退、AI 摘要失败降级
- `test_qq_web.py`：默认端口、事件与历史归一化、端到端收发、工具启停

### 记忆系统

- `test_long_term_memory.py`：作用域隔离、关键词召回、时间衰减
- `test_working_memory.py`：群聊窗口注意力、未接住提问

### 多实例与数据隔离

- `test_adapter_config.py`：后端选择、多实例 `active_instance`
- `test_data_scope.py`：业务数据按账号隔离
- `test_paths.py`：路径解析与环境变量覆盖
- `test_persona_instance.py`：人设按实例记忆与恢复

### 版本

- `test_version.py`：`joha.__version__` 与包版本一致性

## 测试设计原则

- **隔离性**：每个测试通过 `isolate_modules` fixture 清理 `sys.modules`，避免模块状态污染
- **Mock 策略**：对外部依赖（AI Provider、OneBot API、文件系统）使用 `MagicMock` / `AsyncMock` / `patch`
- **异步支持**：通过 `pytest-asyncio` 支持 async 测试
- **实际接口适配**：测试用例根据实际 API 调整，不强行假设接口签名
