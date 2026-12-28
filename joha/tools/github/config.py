"""GitHub 工具配置加载。

配置文件：config/github.json（含 token，不入库；模板见 config.example/github.json）。
支持 ${ENV_VAR} / ${ENV_VAR:-default} 环境变量展开。
"""
from __future__ import annotations

import json
import os
from typing import Any

from joha.config.config_manager import expand_env_refs
from joha.config.logger import tprint
from joha.config.paths import OUTPUT_DIR, RUNTIME_CONFIG_DIR, STATE_DIR

GITHUB_CONFIG_FILE = os.path.join(RUNTIME_CONFIG_DIR, "github.json")
DEFAULT_WORKSPACE_DIR = os.path.join(OUTPUT_DIR, "github_workspace")
DEFAULT_STORE_PATH = os.path.join(STATE_DIR, "github_store.json")

_DEFAULTS: dict[str, Any] = {
    # token：github_write_token 要有 repo 写权限（Fork / 提 PR / 评论 / 标签 / 关单）
    "github_write_token": "",
    "github_read_token": "",
    "github_username": "",
    "github_email": "",
    # per-repo token 覆盖：{"owner/repo": "ghp_..."}
    "repo_tokens": {},
    # 监控/操作仓库列表：["owner/repo", ...]
    "active_repos": [],
    # 自动修复工作区 / 任务状态存储
    "workspace_dir": DEFAULT_WORKSPACE_DIR,
    "store_path": DEFAULT_STORE_PATH,
    # Agent 循环
    "max_retries": 3,
    "max_questions": 12,
    "test_command": "pytest",
    "lint_command": "",
    # 功能开关
    "auto_label": True,
    "auto_comment": True,
    "auto_review": True,
    "auto_close_garbage": True,
    "review_mode": "quick",
    # LLM：留空使用 joha 当前 chat provider（config.json 的 chat-llm.active_provider）
    "llm_provider": "",
    "model": "",
}


def load_github_config() -> dict[str, Any]:
    """读取 config/github.json 并与默认值合并；配置损坏时退回默认值并告警。"""
    data: dict[str, Any] = dict(_DEFAULTS)
    try:
        if os.path.exists(GITHUB_CONFIG_FILE):
            with open(GITHUB_CONFIG_FILE, encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                raw = expand_env_refs(raw)
                data.update(raw)
    except Exception as exc:  # noqa: BLE001 - 配置异常不应中断工具调用
        tprint("warning", f"[GitHub] 读取 {GITHUB_CONFIG_FILE} 失败: {exc}")

    # 兼容旧插件配置里的 llm 段：只取 provider / model 名称，不读其 api_key
    llm_cfg = data.get("llm")
    if isinstance(llm_cfg, dict):
        if not data.get("llm_provider"):
            data["llm_provider"] = str(llm_cfg.get("provider_name") or llm_cfg.get("provider") or "")
        if not data.get("model"):
            data["model"] = str(llm_cfg.get("model") or "")

    # token 环境变量兜底
    if not data.get("github_write_token"):
        data["github_write_token"] = os.environ.get("JOHA_GITHUB_TOKEN", "") or ""
    if not data.get("github_read_token"):
        data["github_read_token"] = os.environ.get("JOHA_GITHUB_READ_TOKEN", "") or ""

    # active_repos 归一化为 list[str]
    repos = data.get("active_repos")
    if isinstance(repos, str):
        data["active_repos"] = [r.strip() for r in repos.split(",") if r.strip()]
    elif isinstance(repos, list):
        data["active_repos"] = [str(r).strip() for r in repos if str(r).strip()]
    else:
        data["active_repos"] = []

    # 路径转绝对路径（相对路径按项目根解析）
    for key in ("workspace_dir", "store_path"):
        value = str(data.get(key) or "")
        if not value:
            data[key] = _DEFAULTS[key]
        elif not os.path.isabs(value):
            from joha.config.paths import PROJECT_ROOT
            data[key] = os.path.join(PROJECT_ROOT, value)

    return data


def resolve_repo(config: dict[str, Any], repo: str = "") -> str:
    """解析仓库参数：显式 repo > active_repos 唯一项；多仓库未指定时抛 ValueError。"""
    repo = str(repo or "").strip().strip("/")
    if repo:
        if repo.count("/") != 1 or not all(part.strip() for part in repo.split("/")):
            raise ValueError(f"repo 参数必须是 owner/repo 格式，收到: {repo!r}")
        return repo
    repos = config.get("active_repos") or []
    if len(repos) == 1:
        return str(repos[0])
    if not repos:
        raise ValueError("未配置仓库：请在 config/github.json 的 active_repos 里填写 owner/repo")
    raise ValueError("配置了多个仓库，请用 repo 参数指定：" + ", ".join(repos))
