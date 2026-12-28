"""GitHub 工具群测试：注册、参数解析、配置解析。"""
from __future__ import annotations

import asyncio

from joha.tools.github.config import _DEFAULTS, resolve_repo
from joha.tools.github.tool import TOOLS, _split_command, execute_fix, execute_query, execute_triage


def test_github_group_registers_four_tools():
    names = [t.name for t in TOOLS]
    assert names == ["github", "github_review", "github_triage", "github_fix"]
    by_name = {t.name: t for t in TOOLS}
    # 只读查询不要求管理员；写操作（review/triage/fix）全部 admin_only + side_effect
    assert not by_name["github"].policy.admin_only
    assert not by_name["github"].policy.side_effect
    for name in ("github_review", "github_triage", "github_fix"):
        assert by_name[name].policy.admin_only
        assert by_name[name].policy.side_effect


def test_split_command_handles_llm_and_slash_forms():
    # LLM function calling：action 字段
    assert _split_command("", "list_issues") == ("list_issues", [])
    # 斜杠命令：整串命令在 args 里，action 为默认值
    assert _split_command("list_issues owner/repo", "") == ("list_issues", ["owner/repo"])
    # 默认 action + 纯数字编号（/github_triage 12）
    assert _split_command("12", "auto_label", default_action="auto_label") == ("auto_label", ["12"])


def test_resolve_repo_single_and_multi():
    assert resolve_repo({"active_repos": ["o/r"]}, "") == "o/r"
    assert resolve_repo({"active_repos": ["o/r"]}, "a/b") == "a/b"
    try:
        resolve_repo({"active_repos": ["o/r", "x/y"]}, "")
    except ValueError as exc:
        assert "多个仓库" in str(exc)
    else:
        raise AssertionError("多仓库未指定 repo 时应报错")
    try:
        resolve_repo({"active_repos": []}, "")
    except ValueError as exc:
        assert "未配置仓库" in str(exc)
    else:
        raise AssertionError("未配置仓库时应报错")


def test_query_without_action_reports_usage():
    res = asyncio.run(execute_query())
    assert not res.ok
    assert "缺少 action" in res.content


def test_triage_requires_number():
    res = asyncio.run(execute_triage(action="auto_label"))
    assert not res.ok
    assert "number" in res.content


def test_fix_list_empty(monkeypatch, tmp_path):
    from joha.tools.github import tool as gh_tool

    cfg = dict(_DEFAULTS)
    cfg["store_path"] = str(tmp_path / "store.json")
    monkeypatch.setattr(gh_tool, "load_github_config", lambda: cfg)
    res = asyncio.run(execute_fix(action="list"))
    assert res.ok
    assert "暂无自动修复任务" in res.content
