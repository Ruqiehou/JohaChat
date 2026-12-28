"""搜索工具（全程浏览器渲染）测试。"""
from __future__ import annotations

from joha.tools.search import core as search_core
from joha.tools.search import tool as search_tool_mod
from joha.tools.search.core import (
    ENGINE_ORDER,
    SearchOutcome,
    SearchResult,
    SearchTool,
    format_results,
)


def test_engines_are_all_browser_based():
    # 不再有 api / ddgs 依赖：每个引擎都由浏览器打开搜索页后从 DOM 提取
    assert ENGINE_ORDER[0] == "bing"
    assert set(ENGINE_ORDER) == {"bing", "baidu", "duckduckgo"}
    for spec in search_core.ENGINES.values():
        assert str(spec["url"]).startswith("https://")
        assert spec["item"] and spec["link"] and spec["snippet"]


def test_normalize_url_unwraps_duckduckgo_redirect():
    raw = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa&rut=1"
    assert search_core._normalize_url(raw) == "https://example.com/a"
    assert search_core._normalize_url("https://example.com/b") == "https://example.com/b"
    assert search_core._normalize_url("") == ""


def test_format_results_and_empty():
    text = format_results([
        SearchResult(title="标题", url="https://example.com", snippet="摘要"),
    ])
    assert "1. 标题" in text
    assert "https://example.com" in text
    assert "摘要" in text
    assert format_results([]) == "未找到相关结果"


def test_browser_search_validates_query_and_clamps(monkeypatch):
    tool = SearchTool()
    captured: dict[str, int] = {}

    def fake(engine, query, num_results, timeout_ms=None):
        captured["num_results"] = num_results
        return SearchOutcome(
            ok=True, query=query, engine=engine,
            results=[SearchResult(title="t", url="https://example.com")],
        )

    monkeypatch.setattr(tool, "_search_with_engine", fake)

    assert tool.browser_search("  ").ok is False
    outcome = tool.browser_search("python", 99)
    assert outcome.ok is True
    assert captured["num_results"] == search_core.MAX_NUM_RESULTS


def test_browser_search_falls_back_to_next_engine(monkeypatch):
    tool = SearchTool()
    calls: list[str] = []

    def fake(engine, query, num_results, timeout_ms=None):
        calls.append(engine)
        if engine == "bing":
            return SearchOutcome(ok=False, query=query, engine=engine, error="forced")
        return SearchOutcome(
            ok=True, query=query, engine=engine,
            results=[SearchResult(title="t", url="https://example.com")],
        )

    monkeypatch.setattr(tool, "_search_with_engine", fake)
    outcome = tool.browser_search("python", 3)

    assert calls == ["bing", "baidu"]
    assert outcome.engine == "baidu"
    assert outcome.ok is True


def test_browser_search_reports_all_engine_errors(monkeypatch):
    tool = SearchTool()

    def fake(engine, query, num_results, timeout_ms=None):
        return SearchOutcome(ok=False, query=query, engine=engine, error=f"{engine} 失败")

    monkeypatch.setattr(tool, "_search_with_engine", fake)
    outcome = tool.browser_search("python", 3)

    assert outcome.ok is False
    assert outcome.results == []
    for engine in ENGINE_ORDER:
        assert f"{engine} 失败" in outcome.error


def test_search_with_summary_handles_ai_failure(monkeypatch):
    tool = SearchTool()
    monkeypatch.setattr(tool, "browser_search", lambda q, n: SearchOutcome(
        ok=True, query=q, engine="bing",
        results=[SearchResult(title="t", url="https://example.com", snippet="s")],
    ))
    monkeypatch.setattr(search_core, "summarize_with_ai", lambda *a, **k: "❌ 模型不可用")

    text = tool.search_with_summary("python", 3)
    assert "浏览器" in text
    assert "AI 总结失败" in text
    assert "https://example.com" in text


def test_execute_rejects_empty_query():
    result = search_tool_mod.execute(query="   ")
    assert result.ok is False
    assert result.error_code == "BAD_ARGS"


def test_execute_without_summary_uses_browser(monkeypatch):
    monkeypatch.setattr(
        search_tool_mod, "SearchTool", lambda: SearchTool(),
    )
    tool = search_tool_mod.SearchTool()
    monkeypatch.setattr(tool, "browser_search", lambda q, n: SearchOutcome(
        ok=True, query=q, engine="bing",
        results=[SearchResult(title="标题", url="https://example.com")],
    ))
    monkeypatch.setattr(search_tool_mod, "SearchTool", lambda: tool)

    result = search_tool_mod.execute(query="python", summary=False)
    assert result.ok is True
    assert "引擎: bing（浏览器）" in result.content
    assert "标题" in result.content
