"""GitHub 工具群 —— 移植自 rqhbot github_plugin。

对外工具见 tool.py；底层模块：
- api.py        GitHub REST API 封装（httpx）
- config.py     配置加载（config/github.json）
- llm.py        LLM 适配器（复用 joha 当前 chat provider）
- labeler.py    Issue 标签分类
- closer.py     垃圾 Issue/PR 检测与关闭
- commenter.py  Issue 智能回复
- review.py     PR 自动代码审阅
- agent_loop.py Issue 自动修复（fork → clone → 改代码 → 测试 → PR）
- skills.py     Agent 循环内置工具
- store.py      JSON 键值存储
- stream_writer.py 结构化事件流
"""
