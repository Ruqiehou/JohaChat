"""GitHub 工具群 —— 注册与路由层（逻辑见同目录各模块）。

提供 4 个工具：
- github          只读查询（Issue / PR / diff / README / 目录树 / 标签）
- github_review   LLM 审阅 PR 并提交 review
- github_triage   Issue 自动标签 / 智能回复 / 垃圾检测关闭
- github_fix      后台 Agent 自动修复 Issue（Fork→改代码→测试→PR）

配置：config/github.json（模板见 config.example/github.json）。
LLM 复用 joha 当前 chat provider（见 llm.py）。
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from joha.config.logger import tprint
from joha.tools.base import Tool, ToolPolicy, ToolResult

from . import api
from .closer import try_close_garbage_issue
from .commenter import generate_issue_comment, post_comment
from .config import load_github_config, resolve_repo
from .labeler import apply_labels_to_issue, auto_label_issue
from .llm import LLMClient
from .review import auto_review_pr
from .store import JsonFileStore

# 后台任务引用（避免被 GC）
_BACKGROUND_TASKS: set[asyncio.Task] = set()
# 同一 store_path 复用一个 JsonFileStore（内部有写锁）
_STORES: dict[str, JsonFileStore] = {}
_FIX_PREFIX = "github_fix:"


# ── 小工具 ────────────────────────────────────────────────────────────


def _get_store(cfg: dict[str, Any]) -> JsonFileStore:
    path = str(cfg["store_path"])
    store = _STORES.get(path)
    if store is None:
        store = JsonFileStore(path)
        _STORES[path] = store
    return store


def _split_command(args: str, action: str = "", default_action: str = "") -> tuple[str, list[str]]:
    """把「斜杠命令参数」和「LLM 传的 action」统一成 (action, 剩余 token)。

    - LLM 路径：arguments={"action": "list_issues"}，args="" → ("list_issues", [])
    - 斜杠路径：/gh list_issues owner/repo → args 拿到整串命令（action 是默认值）
    """
    if (args or "").strip():
        tokens = str(args).split()
    elif action:
        tokens = str(action).split()
    else:
        return default_action, []
    if default_action and tokens[0].isdigit():
        return default_action, tokens
    return tokens[0].lower(), tokens[1:]


def _fmt_labels(labels: Any) -> str:
    names: list[str] = []
    for item in labels or []:
        if isinstance(item, dict):
            name = str(item.get("name") or "").strip()
        else:
            name = str(item).strip()
        if name:
            names.append(name)
    return "、".join(names) if names else "无"


def _truncate(text: str, limit: int = 3000) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[: limit - 30] + f"\n...[已截断，原长 {len(text)} 字符]"


def _spawn(coro) -> asyncio.Task | None:
    """后台运行协程：优先挂到 message_engine 的 background tasks，找不到就自己托管。"""
    try:
        from joha.runtime.runtime_context import get_message_engine

        engine = get_message_engine()
        if engine is not None and hasattr(engine, "create_background_task"):
            return engine.create_background_task(coro)
    except Exception:  # noqa: BLE001 - 退化为 asyncio.create_task
        pass

    try:
        task = asyncio.create_task(coro)
    except RuntimeError:
        coro.close()
        return None
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return task


# ── 只读查询 ──────────────────────────────────────────────────────────


async def execute_query(
    args: str = "",
    action: str = "",
    repo: str = "",
    number: int = 0,
    state: str = "open",
    limit: int = 10,
    **kw: Any,
) -> ToolResult:
    """GitHub 只读查询入口。"""
    act, rest = _split_command(args, action)
    for tok in rest:
        if not repo and "/" in tok:
            repo = tok
        elif tok.isdigit() and not number:
            number = int(tok)
        elif tok in ("open", "closed", "all"):
            state = tok

    if not act:
        return ToolResult(False, "缺少 action：list_issues / get_issue / list_pulls / get_pr / pr_diff / pr_files / readme / tree / labels")

    try:
        cfg = load_github_config()
        repo = resolve_repo(cfg, repo)
    except ValueError as exc:
        return ToolResult(False, str(exc), error_code="BAD_ARGS")

    try:
        if act == "list_issues":
            issues = await api.list_repo_issues(repo, cfg, state=state, per_page=max(1, min(int(limit or 10), 30)))
            if not issues:
                return ToolResult(True, f"{repo} 当前没有 {state} 的 Issue")
            lines = [f"{repo} 的 Issue（state={state}，共 {len(issues)} 条）："]
            for it in issues:
                lines.append(
                    f"#{it.get('number')} {it.get('title', '')}  标签: {_fmt_labels(it.get('labels'))}  "
                    f"作者: {(it.get('user') or {}).get('login', '?')}"
                )
            return ToolResult(True, "\n".join(lines))

        if act == "get_issue":
            if not number:
                return ToolResult(False, "get_issue 需要 number（Issue 编号）", error_code="BAD_ARGS")
            issue = await api.get_issue(repo, number, cfg)
            if issue is None:
                return ToolResult(False, f"未找到 Issue #{number}（{repo}）")
            comments = await api.get_issue_comments(repo, number, cfg)
            head = (
                f"#{issue.get('number')} {issue.get('title', '')}  [{issue.get('state')}]\n"
                f"作者: {(issue.get('user') or {}).get('login', '?')}  标签: {_fmt_labels(issue.get('labels'))}\n"
                f"内容:\n{(issue.get('body') or '（无正文）')[:1500]}"
            )
            if comments:
                c_lines = [f"\n评论（{len(comments)} 条）："]
                for c in comments[-10:]:
                    c_lines.append(f"- {(c.get('user') or {}).get('login', '?')}: {(c.get('body') or '')[:200]}")
                head += "\n".join(c_lines)
            return ToolResult(True, head)

        if act == "list_pulls":
            pulls = await api.list_repo_pulls(repo, cfg, state=state, per_page=max(1, min(int(limit or 10), 30)))
            if not pulls:
                return ToolResult(True, f"{repo} 当前没有 {state} 的 PR")
            lines = [f"{repo} 的 PR（state={state}，共 {len(pulls)} 条）："]
            for pr in pulls:
                lines.append(
                    f"#{pr.get('number')} {pr.get('title', '')}  作者: {(pr.get('user') or {}).get('login', '?')}"
                )
            return ToolResult(True, "\n".join(lines))

        if act == "get_pr":
            if not number:
                return ToolResult(False, "get_pr 需要 number（PR 编号）", error_code="BAD_ARGS")
            pr = await api.get_pr(repo, number, cfg)
            if pr is None:
                return ToolResult(False, f"未找到 PR #{number}（{repo}）")
            files = await api.get_pr_files(repo, number, cfg)
            lines = [
                f"#{pr.get('number')} {pr.get('title', '')}  [{pr.get('state')}]",
                f"作者: {(pr.get('user') or {}).get('login', '?')}  分支: {pr.get('head', {}).get('ref', '?')} → {pr.get('base', {}).get('ref', '?')}",
                f"内容:\n{(pr.get('body') or '（无描述）')[:1200]}",
            ]
            if files:
                lines.append(f"改动文件（{len(files)} 个）：")
                for f in files[:20]:
                    lines.append(f"- {f.get('filename')}  +{f.get('additions', 0)}/-{f.get('deletions', 0)}")
            return ToolResult(True, "\n".join(lines))

        if act == "pr_diff":
            if not number:
                return ToolResult(False, "pr_diff 需要 number（PR 编号）", error_code="BAD_ARGS")
            diff = await api.get_pr_diff(repo, number, cfg)
            if not diff.strip():
                return ToolResult(True, f"PR #{number} 没有可读的 diff")
            return ToolResult(True, _truncate(diff, 6000))

        if act == "pr_files":
            if not number:
                return ToolResult(False, "pr_files 需要 number（PR 编号）", error_code="BAD_ARGS")
            files = await api.get_pr_files(repo, number, cfg)
            if not files:
                return ToolResult(True, f"PR #{number} 没有改动文件")
            lines = [f"PR #{number} 改动文件（{len(files)} 个）："]
            for f in files[:30]:
                lines.append(f"- {f.get('filename')}  {f.get('status', '')}  +{f.get('additions', 0)}/-{f.get('deletions', 0)}")
            return ToolResult(True, "\n".join(lines))

        if act == "readme":
            text = await api.get_readme(repo, cfg)
            if not text:
                return ToolResult(False, f"{repo} 没有 README")
            return ToolResult(True, _truncate(text, 6000))

        if act == "tree":
            items = await api.get_repo_file_tree(repo, cfg)
            if not items:
                return ToolResult(False, f"无法获取 {repo} 的目录结构")
            lines = [f"{repo} 顶层目录结构："]
            for it in items[:50]:
                icon = "📁" if it.get("type") == "dir" else "📄"
                lines.append(f"{icon} {it.get('name', '?')}")
            return ToolResult(True, "\n".join(lines))

        if act == "labels":
            labels = await api.get_labels(repo, cfg)
            if not labels:
                return ToolResult(True, f"{repo} 没有标签")
            names = [lb.get("name", "") for lb in labels if lb.get("name")]
            return ToolResult(True, f"{repo} 标签（{len(names)} 个）：" + "、".join(names))

        return ToolResult(False, f"未知 action: {act}", error_code="BAD_ARGS")
    except Exception as exc:  # noqa: BLE001
        tprint("error", f"[GitHub] 查询失败: {exc}")
        return ToolResult(False, f"GitHub 查询失败: {exc}", error_code="GITHUB_ERROR")


# ── PR 审阅 ───────────────────────────────────────────────────────────


async def execute_review(
    args: str = "",
    repo: str = "",
    number: int = 0,
    mode: str = "",
    **kw: Any,
) -> ToolResult:
    """用 LLM 审阅 PR 并提交 review。"""
    tokens = (args or "").split()
    for tok in tokens:
        if tok.isdigit() and not number:
            number = int(tok)
        elif tok in ("quick", "deep"):
            mode = tok
        elif not repo and "/" in tok:
            repo = tok

    if not number:
        return ToolResult(False, "需要 number（PR 编号）", error_code="BAD_ARGS")

    try:
        cfg = load_github_config()
        repo = resolve_repo(cfg, repo)
    except ValueError as exc:
        return ToolResult(False, str(exc), error_code="BAD_ARGS")

    review_mode = mode if mode in ("quick", "deep") else str(cfg.get("review_mode") or "quick")
    try:
        pr_data = await api.get_pr(repo, number, cfg)
        if pr_data is None:
            return ToolResult(False, f"未找到 PR #{number}（{repo}）")
        result = await auto_review_pr(pr_data, repo, LLMClient.from_config(cfg), cfg, review_mode)
        if "error" in result:
            return ToolResult(False, f"PR #{number} 审阅失败: {result['error']}", error_code="GITHUB_ERROR")
        return ToolResult(
            True,
            f"PR #{number} 审阅完成（{review_mode} 模式）\n"
            f"结论: {result.get('verdict', 'N/A')}（{result.get('issues_count', 0)} 个问题）\n"
            f"摘要: {result.get('summary', '')}",
        )
    except Exception as exc:  # noqa: BLE001
        tprint("error", f"[GitHub] PR 审阅失败: {exc}")
        return ToolResult(False, f"PR 审阅失败: {exc}", error_code="GITHUB_ERROR")


# ── Issue 标签 / 回复 / 关闭 ──────────────────────────────────────────


async def execute_triage(
    args: str = "",
    action: str = "auto_label",
    repo: str = "",
    number: int = 0,
    **kw: Any,
) -> ToolResult:
    """Issue 自动标签 / 智能回复 / 垃圾检测关闭。"""
    act, rest = _split_command(args, action, default_action="auto_label")
    if not act:
        act = "auto_label"
    for tok in rest:
        if tok.isdigit() and not number:
            number = int(tok)
        elif not repo and "/" in tok:
            repo = tok

    if not number:
        return ToolResult(False, "需要 number（Issue 编号）", error_code="BAD_ARGS")

    try:
        cfg = load_github_config()
        repo = resolve_repo(cfg, repo)
    except ValueError as exc:
        return ToolResult(False, str(exc), error_code="BAD_ARGS")

    try:
        issue = await api.get_issue(repo, number, cfg)
        if issue is None:
            return ToolResult(False, f"未找到 Issue #{number}（{repo}）")

        if act == "auto_label":
            llm = LLMClient.from_config(cfg)
            labels = await auto_label_issue(issue, repo, cfg, llm)
            applied = await apply_labels_to_issue(repo, number, labels, cfg)
            if not applied:
                return ToolResult(False, f"标签计算完成但应用失败: {labels}", error_code="GITHUB_ERROR")
            return ToolResult(True, f"Issue #{number} 已自动打标签: {_fmt_labels(labels)}")

        if act == "comment":
            llm = LLMClient.from_config(cfg)
            label_names = [lb.get("name", "") for lb in (issue.get("labels") or []) if lb.get("name")]
            comment = await generate_issue_comment(issue, label_names, repo, llm, cfg)
            ok = await post_comment(repo, number, comment, cfg)
            if not ok:
                return ToolResult(False, f"Issue #{number} 评论发表失败", error_code="GITHUB_ERROR")
            return ToolResult(True, f"Issue #{number} 已回复：\n{_truncate(comment, 1200)}")

        if act == "close_garbage":
            llm = LLMClient.from_config(cfg)
            closed = await try_close_garbage_issue(issue, repo, llm, cfg)
            if closed:
                return ToolResult(True, f"Issue #{number} 判定为垃圾/无效，已关闭")
            return ToolResult(True, f"Issue #{number} 判定为正常提交，未关闭")

        return ToolResult(False, f"未知 action: {act}（可用 auto_label / comment / close_garbage）", error_code="BAD_ARGS")
    except Exception as exc:  # noqa: BLE001
        tprint("error", f"[GitHub] Issue 处理失败: {exc}")
        return ToolResult(False, f"Issue 处理失败: {exc}", error_code="GITHUB_ERROR")


# ── Agent 自动修复 ────────────────────────────────────────────────────


async def _run_fix_task(task_id: str, task_data: dict[str, Any], cfg: dict[str, Any]) -> None:
    """后台执行一次自动修复并回写状态。"""
    from .agent_loop import run_agent_loop

    store = _get_store(cfg)
    key = f"{_FIX_PREFIX}{task_id}"

    def _update(**fields: Any) -> None:
        rec = store.get(key) or dict(task_data)
        rec.update(fields)
        store.set(key, rec)

    try:
        result = await run_agent_loop(task_data, cfg, LLMClient.from_config(cfg))
        success = bool(result.get("success"))
        _update(
            status="DONE" if success else "FAILED",
            pr_url=result.get("pr_url", ""),
            summary=result.get("summary", ""),
            finished_at=time.time(),
        )
        tprint(
            "info",
            f"[GitHub] 自动修复结束 task={task_id} success={success} pr={result.get('pr_url', '')}",
        )
    except Exception as exc:  # noqa: BLE001
        tprint("error", f"[GitHub] 自动修复异常 task={task_id}: {exc}")
        try:
            _update(status="FAILED", error=str(exc), finished_at=time.time())
        except Exception:  # noqa: BLE001
            pass


async def execute_fix(
    args: str = "",
    action: str = "start",
    repo: str = "",
    number: int = 0,
    task_id: str = "",
    **kw: Any,
) -> ToolResult:
    """后台启动 Issue 自动修复；status/list 查任务。"""
    act, rest = _split_command(args, action, default_action="start")
    if not act:
        act = "start"
    for tok in rest:
        if tok.isdigit() and not number:
            number = int(tok)
        elif not repo and "/" in tok:
            repo = tok

    try:
        cfg = load_github_config()
    except Exception as exc:  # noqa: BLE001
        return ToolResult(False, f"读取配置失败: {exc}", error_code="CONFIG_ERROR")

    try:
        store = _get_store(cfg)

        if act == "start":
            if not number:
                return ToolResult(False, "start 需要 number（Issue 编号）", error_code="BAD_ARGS")
            repo = resolve_repo(cfg, repo)
            issue = await api.get_issue(repo, number, cfg)
            if issue is None:
                return ToolResult(False, f"未找到 Issue #{number}（{repo}）")

            task_id = uuid.uuid4().hex[:12]
            task_data = {
                "task_id": task_id,
                "repo": repo,
                "issue_number": number,
                "issue_title": issue.get("title", ""),
                "issue_body": issue.get("body", ""),
                "labels": [lb.get("name", "") for lb in (issue.get("labels") or []) if lb.get("name")],
                "status": "FIXING",
                "created_at": time.time(),
            }
            store.set(f"{_FIX_PREFIX}{task_id}", task_data)

            task = _spawn(_run_fix_task(task_id, task_data, cfg))
            if task is None:
                store.set(f"{_FIX_PREFIX}{task_id}", {**task_data, "status": "FAILED", "error": "无法创建后台任务"})
                return ToolResult(False, "无法创建后台任务（当前没有运行中的事件循环）", error_code="INTERNAL_ERROR")

            return ToolResult(
                True,
                f"已启动自动修复任务 task_id={task_id}（仓库 {repo} Issue #{number}）\n"
                f"可用 action=status task_id={task_id} 查询结果",
            )

        if act == "status":
            if task_id:
                rec = store.get(f"{_FIX_PREFIX}{task_id}")
                if not rec:
                    return ToolResult(False, f"未找到任务 {task_id}")
                return ToolResult(True, _fmt_task(rec))
            tasks = _list_fix_tasks(store)
            if not tasks:
                return ToolResult(True, "暂无自动修复任务")
            lines = [f"自动修复任务（{len(tasks)} 个）："]
            lines.extend(_fmt_task_line(t) for t in tasks[-10:])
            return ToolResult(True, "\n".join(lines))

        if act == "list":
            tasks = _list_fix_tasks(store)
            if not tasks:
                return ToolResult(True, "暂无自动修复任务")
            lines = [f"自动修复任务（{len(tasks)} 个）："]
            lines.extend(_fmt_task_line(t) for t in tasks[-10:])
            return ToolResult(True, "\n".join(lines))

        return ToolResult(False, f"未知 action: {act}（可用 start / status / list）", error_code="BAD_ARGS")
    except ValueError as exc:
        return ToolResult(False, str(exc), error_code="BAD_ARGS")
    except Exception as exc:  # noqa: BLE001
        tprint("error", f"[GitHub] 自动修复入口失败: {exc}")
        return ToolResult(False, f"自动修复失败: {exc}", error_code="GITHUB_ERROR")


def _list_fix_tasks(store: JsonFileStore) -> list[dict[str, Any]]:
    items = [
        rec for key, rec in store.all().items()
        if key.startswith(_FIX_PREFIX) and isinstance(rec, dict)
    ]
    items.sort(key=lambda r: float(r.get("created_at", 0) or 0))
    return items


def _fmt_task_line(rec: dict[str, Any]) -> str:
    return (
        f"- {rec.get('task_id', '?')}  {rec.get('status', '?')}  "
        f"{rec.get('repo', '?')}#{rec.get('issue_number', '?')}  {rec.get('issue_title', '')}"
    )


def _fmt_task(rec: dict[str, Any]) -> str:
    lines = [
        f"任务 {rec.get('task_id', '?')} 状态: {rec.get('status', '?')}",
        f"Issue: {rec.get('repo', '?')}#{rec.get('issue_number', '?')} - {rec.get('issue_title', '')}",
    ]
    if rec.get("pr_url"):
        lines.append(f"PR: {rec['pr_url']}")
    if rec.get("summary"):
        lines.append(f"摘要: {_truncate(str(rec['summary']), 800)}")
    if rec.get("error"):
        lines.append(f"错误: {rec['error']}")
    return "\n".join(lines)


# ── 注册 ──────────────────────────────────────────────────────────────


github_tool = Tool(
    name="github",
    description=(
        "GitHub 只读查询（不修改仓库）：查看配置仓库的 Issue / PR / diff / README / 目录树 / 标签。"
        "action 必填：list_issues（列 Issue）/ get_issue（Issue 详情+评论）/ list_pulls / get_pr / "
        "pr_diff / pr_files / readme / tree / labels。repo 留空默认用 config/github.json 的 "
        "active_repos（仅一个仓库时）；number 为 Issue 或 PR 编号。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "list_issues", "get_issue", "list_pulls", "get_pr",
                    "pr_diff", "pr_files", "readme", "tree", "labels",
                ],
                "description": "查询动作",
            },
            "repo": {"type": "string", "description": "owner/repo，留空用配置里的 active_repos"},
            "number": {"type": "integer", "description": "Issue 或 PR 编号"},
            "state": {
                "type": "string",
                "enum": ["open", "closed", "all"],
                "default": "open",
                "description": "列表过滤：open / closed / all",
            },
            "limit": {"type": "integer", "default": 10, "description": "返回条数上限（最多 30）"},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
    handler=execute_query,
    policy=ToolPolicy(network_access=True),
    category="github",
    aliases=["gh", "代码库", "代码仓库"],
)

github_review_tool = Tool(
    name="github_review",
    description=(
        "用 LLM 审阅指定 PR 并把结构化审阅报告作为 review 提交到 GitHub："
        "按正确性/安全性/风格/测试/性能给结论（approve/comment/request_changes）。"
        "需要 number（PR 编号），mode 可选 quick（默认）或 deep。仅管理员可用。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "number": {"type": "integer", "description": "PR 编号"},
            "repo": {"type": "string", "description": "owner/repo，留空用配置里的 active_repos"},
            "mode": {
                "type": "string",
                "enum": ["quick", "deep"],
                "description": "审阅模式，默认取配置 review_mode（quick）",
            },
        },
        "required": ["number"],
        "additionalProperties": False,
    },
    handler=execute_review,
    policy=ToolPolicy(
        admin_only=True,
        network_access=True,
        ai_model_access=True,
        side_effect=True,
        timeout_seconds=120,
    ),
    category="github",
    aliases=["gh_review", "审阅pr"],
)

github_triage_tool = Tool(
    name="github_triage",
    description=(
        "对指定 Issue 做自动处理（会修改 GitHub）："
        "action=auto_label（LLM 自动分类打标签）/ comment（LLM 生成友好回复并发表评论）/ "
        "close_garbage（LLM 判定垃圾/无效后关闭）。需要 number（Issue 编号）。仅管理员可用。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["auto_label", "comment", "close_garbage"],
                "description": "处理动作",
            },
            "number": {"type": "integer", "description": "Issue 编号"},
            "repo": {"type": "string", "description": "owner/repo，留空用配置里的 active_repos"},
        },
        "required": ["action", "number"],
        "additionalProperties": False,
    },
    handler=execute_triage,
    policy=ToolPolicy(
        admin_only=True,
        network_access=True,
        ai_model_access=True,
        side_effect=True,
        timeout_seconds=120,
    ),
    category="github",
    aliases=["gh_triage", "工单处理"],
)

github_fix_tool = Tool(
    name="github_fix",
    description=(
        "启动 Issue 自动修复 Agent（后台运行）：Fork 仓库 → Clone → LLM 分析并修改代码 → 跑测试 → 提交并创建 PR。"
        "action=start 需要 number（Issue 编号），返回 task_id；action=status/list 查询任务状态。"
        "需要配置 github_write_token。仅管理员可用。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["start", "status", "list"],
                "default": "start",
                "description": "start 启动修复，status 查任务，list 列任务",
            },
            "number": {"type": "integer", "description": "Issue 编号（start 时必填）"},
            "repo": {"type": "string", "description": "owner/repo，留空用配置里的 active_repos"},
            "task_id": {"type": "string", "description": "任务 ID（status 时可选）"},
        },
        "additionalProperties": False,
    },
    handler=execute_fix,
    policy=ToolPolicy(
        admin_only=True,
        network_access=True,
        ai_model_access=True,
        subprocess_access=True,
        filesystem_write=True,
        side_effect=True,
    ),
    category="github",
    aliases=["gh_fix", "自动修复"],
)

TOOLS = [github_tool, github_review_tool, github_triage_tool, github_fix_tool]

TOOL_META = {
    "name": "github",
    "description": github_tool.description,
    "category": "github",
    "aliases": github_tool.aliases,
    "parameters": github_tool.parameters,
}
