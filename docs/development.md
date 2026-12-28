# Joha 二次开发指南

## 1. 开发环境搭建

### 1.1 前置要求

- Python >= 3.10
- 运行中的 NapCatQQ（WebSocket 端口开放）
- Git

### 1.2 安装步骤

```bash
# 1. 克隆项目
git clone <your-repo-url>
cd Joha

# 2. 创建虚拟环境（推荐）
python -m venv venv
venv\Scripts\activate  # Windows
# source venv/bin/activate  # macOS/Linux

# 3. 安装依赖
pip install -r requirements.txt

# 4. 复制配置文件
cp config.example/config.json config/config.json
cp config.example/*.json config/

# 5. 编辑配置文件
#    config/config.json      — 填入 API Key
#    config/connection.yaml — 填入 WebSocket 地址和 QQ 号

# 6. 确保 NapCatQQ 已启动，然后运行
python run.py
```

---

## 2. 项目结构速查

```
Joha/
├── run.py                          # 统一启动入口
├── setup.py                        # 环境检查与步骤助手
├── install_napcat.ps1              # NapCatQQ 安装脚本（Windows）
├── requirements.txt                # Python 依赖
├── CHANGELOG.md                    # 更新日志
│
├── config/                          # 运行时配置（不入库，模板见 config.example/）
│   ├── config.json                 # LLM 核心配置（chat-llm / vl-llm）
│   ├── message_queue.json          # 消息队列合并参数
│   ├── message_split.json          # 智能分句与打字延迟
│   ├── profile_refresh.json        # 画像后台整理节流参数
│   ├── bot.json                    # 机器人全局模式
│   ├── connection.yaml             # OneBot 后端连接配置（含凭据）
│   └── personas/<实例>/<id>.json    # 人设正文
├── config.example/                  # 配置模板（入库）
├── data/                            # 运行时数据（自动创建）
│   ├── logs/                       # 运行日志
│   ├── system/                     # 凭证
│   ├── output/                     # 工具产出
│   └── instances/<实例>/           # 按账号隔离的业务数据
│
├── joha/                           # 核心代码包
│   ├── adapter/                    # OneBot 适配层（transport/protocol，支持 napcat/snowluma）
│   ├── engine/                     # 应用编排层
│   ├── messaging/                  # 消息处理层
│   ├── commands/                   # 命令系统
│   ├── runtime/                    # 运行时支撑
│   ├── ai/                         # AI 驱动层
│   ├── decision/                   # 决策大脑层
│   ├── managers/                   # 数据管理层
│   ├── memory/                     # 分层记忆
│   ├── tools/                      # 工具层
│   └── config/                     # 配置与基础设施
│
├── tests/                          # 单元测试
├── docs/                           # 文档目录
└── README.md                       # 项目说明
```

---

## 3. 添加新命令

命令系统基于注册表。以添加 `/天气 <城市>` 为例，编辑 `joha/commands/commands_user.py`：

```python
from joha.commands.command_registry import get_command_registry

_registry = get_command_registry()


@_registry.register("/天气", description="查询城市天气", category="general")
async def cmd_weather(group_id: int, args: list, **kwargs):
    city = args[1].strip() if len(args) >= 2 else ""
    if not city:
        return "请指定城市，例如：/天气 北京"
    return await fetch_weather(city)
```

添加自然语言别名（可选），编辑 `joha/commands/commands.py` 的 `FALLBACK_COMMAND_ALIASES`：

```python
FALLBACK_COMMAND_ALIASES = {
    # ... 已有别名
    "天气": "/天气",
    "查天气": "/天气",
}
```

---

## 4. 添加新工具

工具系统使用代码内 `Tool` 定义，ToolRegistry 自动扫描 `joha/tools/` 下各子目录并注册。

### 步骤

1. 在 `joha/tools/` 下新建目录（如 `weather/`）
2. 创建 `tool.py`，导出 `TOOLS`（或单个 `Tool`）：
   ```python
   from joha.tools.base import Tool, ToolPolicy, ToolResult

   async def execute_weather(args: str = "", group_id: str = None, **kwargs):
       city = (args or "").strip()
       if not city:
           return ToolResult(False, "请指定城市")
       return ToolResult(True, f"{city}今天晴，25°C")

   weather_tool = Tool(
       name="weather",
       description="查询指定城市的天气",
       parameters={
           "type": "object",
           "properties": {"city": {"type": "string", "description": "城市名"}},
           "required": ["city"],
       },
       handler=execute_weather,
       policy=ToolPolicy(requires_group_id=True),
       category="general",
       aliases=["天气", "w"],
   )

   TOOLS = [weather_tool]
   ```
3. 可选：创建 `core.py` 放真实实现，`tool.py` 调用它
4. 重启 Bot，ToolRegistry 自动发现
5. 用户发 `/weather 北京` 或 `/天气 北京` 即可使用

### 文件职责

| 文件 | 是否必需 | 说明 |
|------|---------|------|
| `tool.py` | 必需 | `Tool` 定义与处理函数 |
| `core.py` | 可选 | 真实实现，被 `tool.py` 调用 |
| `__init__.py` | 可选 | 导出 `TOOLS` |

---

## 5. 配置系统

### 5.1 连接配置

`config/connection.yaml`（首次部署从 `config.example/connection.yaml` 复制）：

```yaml
# 选择 OneBot 后端：napcat / snowluma
adapter: snowluma

snowluma:
  active_instance: main
  instances:
    main:
      label: 主号
      ws_uri: ws://localhost:3001
      ws_token: 你的token
      bt_uin: '你的QQ号'
      persona: joha
```

### 5.2 机器人配置

`config/config.json`（首次部署从 `config.example/config.json` 复制）：

```json
{
  "chat-llm": {
    "active_provider": "deepseek",
    "providers": [
      {
        "name": "deepseek",
        "api_key": "${JOHA_DEEPSEEK_API_KEY}",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-flash",
        "default": true
      }
    ]
  }
}
```

### 5.3 决策参数

`config/reply_decision.json`：回复概率计算参数，支持热重载。

---

## 6. 日志系统

```python
from joha.config.logger import tprint, johalog_logger, ai_logger

tprint("info", "消息内容")           # 终端 + 文件
johalog_logger.info("详细日志")       # 仅文件
ai_logger.info("AI 相关日志")         # AI 专用
```

日志文件位于 `data/logs/`，按日期分文件。

---

## 7. 测试

### 7.1 运行测试

```bash
python -m pytest tests -q       # 全部测试
python tests/run.py             # unittest 运行器
```

### 7.2 测试 WebSocket 连接

```python
from joha.runtime.runtime_context import get_bot_api

api = get_bot_api()
if api is not None:
    await api.send_group_message(group_id=123, message="测试")
```

### 7.3 测试 LLM 调用

```python
from joha.ai.generator import generator
import asyncio

async def test():
    response = await generator.chat(
        messages=[{"role": "user", "content": "你好，请介绍一下自己"}],
    )
    print(response)

asyncio.run(test())
```

---

## 8. 热重载

开发时可启用模块热重载，监控 `Joha/` 目录文件变化：

```python
from joha.runtime.hot_reload import hot_reloader

hot_reloader.start()
# 修改 Joha/ 下的 .py 文件会自动重载
hot_reloader.stop()
```

也可以在 `config/connection.yaml` 中开启：

```yaml
settings:
  hot_reload: true
```
