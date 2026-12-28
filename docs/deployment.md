# Joha 部署运维文档

## 1. 环境准备

### 1.1 系统要求

| 项目 | 最低要求 | 推荐配置 |
|------|----------|----------|
| 操作系统 | Windows / Linux / macOS | Linux (Ubuntu 20.04+) |
| Python | >= 3.11 | >= 3.12 |
| 内存 | 1 GB | 2 GB+ |
| 磁盘 | 500 MB | 2 GB+ |
| 网络 | 需访问 LLM API 端点 | 稳定的公网连接 |

### 1.2 前置软件

- **NapCatQQ**: 需在机器上运行 NapCatQQ 实例，并开启 WebSocket 正向连接
- **Python**: 确保 `python3 --version` >= 3.11
- **pip**: 用于安装依赖包

---

## 2. Python 环境配置

```bash
# 创建虚拟环境
python -m venv venv

# 激活虚拟环境
# Windows
venv\Scripts\activate
# macOS / Linux
source venv/bin/activate

# 安装依赖
pip install -r requirements.txt
```

---

## 3. 配置文件部署

### 3.1 创建配置文件

```bash
# 主配置（复制示例文件）
cp config.example/config.json config/config.json

# 拆分出去的功能段配置（缺失时自动回退到 config.json 的同名段，可按需复制）
cp config.example/message_queue.json config/message_queue.json
cp config.example/message_split.json config/message_split.json
cp config.example/profile_refresh.json config/profile_refresh.json
cp config.example/bot.json config/bot.json

# 连接配置（首次部署时复制模板，再填本机凭据）
cp config.example/connection.yaml config/connection.yaml
```

### 3.2 编辑 connection.yaml

```yaml
# 选择 OneBot 后端：napcat / snowluma
adapter: snowluma

napcat:
  ws_uri: ws://localhost:3002          # NapCat WebSocket 地址
  ws_token: 你的token                  # 无鉴权留空
  auto_start: false                    # 是否允许 Joha 拉起 NapCat（仅 Windows）

snowluma:
  active_instance: main
  instances:
    main:
      label: 主号
      ws_uri: ws://localhost:3001      # SnowLuma WebSocket 地址（默认 3001）
      ws_token: 你的token
      bt_uin: '你的QQ号'
      persona: joha
```

> `adapter` 决定实际生效的后端段：`napcat` 与 `snowluma` 均为 OneBot 11 正向 WebSocket，二者的 `ws_uri` 默认端口分别为 3002 / 3001。

### 3.3 编辑 config.json

```json
{
  "chat-llm": {
    "active_provider": "deepseek",
    "providers": [
      {
        "name": "deepseek",
        "label": "深度求索",
        "api_key": "${JOHA_DEEPSEEK_API_KEY}",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-flash",
        "default": true
      }
    ]
  }
}
```

管理员名单在 `config/admin_config.json`：

```json
{"admins": ["你的管理员QQ号"]}
```

---

## 4. NapCatQQ 部署

### 4.1 下载 NapCatQQ

从 [NapCatQQ GitHub](https://github.com/NapNeko/NapCatQQ) 下载最新版本。

### 4.2 配置 WebSocket

在 NapCatQQ 配置中启用 WebSocket 正向连接：

```json
{
  "ws": {
    "enable": true,
    "host": "0.0.0.0",
    "port": 3002
  }
}
```

### 4.3 登录

在 NapCatQQ WebUI（默认 http://localhost:6099）完成登录。

---

## 5. 启动机器人

### 5.1 开发模式（前台运行）

```bash
python run.py
```

### 5.2 后台运行

**Linux (使用 nohup):**

```bash
nohup python run.py > joha.out 2>&1 &
```

**Linux (使用 systemd):**

创建 `/etc/systemd/system/joha.service`：

```ini
[Unit]
Description=Joha Bot Service
After=network.target

[Service]
Type=simple
User=youruser
WorkingDirectory=/path/to/Joha
ExecStart=/path/to/Joha/venv/bin/python run.py
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable Joha
sudo systemctl start Joha
sudo systemctl status Joha
```

**Windows (使用任务计划程序):**

1. 打开"任务计划程序"
2. 创建基本任务 → 触发器：系统启动时
3. 操作：启动程序 `python run.py`
4. 起始于：`D:\asato\Joha`

---

## 6. 运行监控

### 6.1 查看实时日志

```bash
# Linux/macOS  
tail -f data/logs/joha.log

# Windows PowerShell
Get-Content data/logs/joha.log -Wait
```

### 6.2 在群内监控

```
/统计     # 查看运行统计
/群状态   # 查看当前群状态
/模式     # 查看当前模式
```

### 6.3 健康检查

```python
# 检查机器人是否在线
from joha.runtime.runtime_context import get_bot_api

# get_bot_api() 非 None 且 WebSocket 连接正常，即在线
```

---

## 7. 数据备份

### 7.1 需要备份的目录

| 路径 | 内容 | 重要程度 |
|------|------|----------|
| `data/instances/main/legacy/styles/` | 风格学习数据 | 高 |
| `config/personas/<实例>/` | 人设数据 | 高 |
| `data/instances/main/legacy/history/` | 聊天历史 | 中 |
| `data/instances/main/conversations/` | 群对话记忆 | 中 |
| `data/instances/main/memory/` | 群长期记忆 | 中 |
| `data/instances/main/config/user_profiles.json` | 用户画像 | 中 |
| `data/instances/main/config/group_modes.json` | 群组模式 | 低 |
| `config/config.json` | 配置文件 | 高 |

### 7.2 备份脚本（Linux）

```bash
#!/bin/bash
# backup.sh - Joha 数据备份脚本

BACKUP_DIR="./backups/$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"

cp -r data "$BACKUP_DIR/data"
cp -r config "$BACKUP_DIR/config"
cp data/instances/main/config/user_profiles.json "$BACKUP_DIR/"

echo "备份完成: $BACKUP_DIR"
```

### 7.3 定时备份

```bash
# crontab -e
# 每天凌晨 2 点备份
0 2 * * * /path/to/Joha/backup.sh
```

---

## 8. 更新升级

### 8.1 更新步骤

```bash
# 1. 停止机器人
sudo systemctl stop Joha

# 2. 备份数据
./backup.sh

# 3. 拉取最新代码
git pull origin main

# 4. 更新依赖
pip install -r requirements.txt

# 5. 检查配置文件变更
# 对比 config.example/ 看是否有新增配置项

# 6. 重启机器人
sudo systemctl start Joha
```

### 8.2 配置文件合并

升级后，检查示例配置文件中是否有新增字段，手动合并到你的 `config.json` 中：

```bash
diff config.example/config.json config/config.json
```

---

## 9. 安全建议

1. **不要提交密钥**: 整个 `config/` 已在 `.gitignore` 中，仓库只保留 `config.example/` 模板；`connection.yaml` 的 `ws_token` 等凭据只写本地
2. **密钥走环境变量**: LLM API Key 用 `.env` 中的 `Joha_*_API_KEY` 提供，配置文件里保留 `${Joha_*_API_KEY}` 占位符
3. **限制管理员**: 管理员 QQ 号应控制在最小范围
4. **定期更换密钥**: LLM API Key 与 OneBot token 定期更换
5. **日志清理**: 定期清理 `data/logs/` 中的旧日志文件

---

## 10. 性能优化

### 10.1 冷却时间调优

如果 API 调用频繁，可增大冷却间隔（`joha/decision/cooldown.py` 中 `min_interval` 参数，默认 2 秒），或调整 `reply_decision.json` 中 `length_bonuses.rate_limit_score`（默认 -3.0，越负限制越强）。

### 10.2 消息队列优化

```json
{
  "merge_window": 180.0,     // 增大窗口减少调用
  "max_queue_size": 8         // 增大队列容量
}
```

### 10.3 LLM 选型建议

| 场景 | 推荐模型 | 原因 |
|------|----------|------|
| 日常闲聊 | DeepSeek-V4-Flash | 性价比高，中文优秀 |
| 技术问答 | Qwen-Plus / DeepSeek | 技术能力强劲 |
| 高并发群 | 轻量模型 | 响应快，成本低 |
