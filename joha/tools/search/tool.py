"""
搜索工具 - 注册与分发层
逻辑实现见 joha.tools.search.core（SearchTool，全程浏览器渲染提取）
"""
from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.search.core import DEFAULT_NUM_RESULTS, SearchTool, format_results

SEARCH_TOOL_META = {
    "name": "search",
    "description": (
        "用浏览器搜索实时信息并智能总结：Playwright 渲染搜索页后从 DOM 提取"
        "标题/链接/摘要（默认 Bing，失败自动回退百度、DuckDuckGo），可选用主 LLM 总结。"
    ),
    "category": "web",
    "aliases": ["s", "sr", "search_real"],
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "搜索关键词",
            },
            "num_results": {
                "type": "integer",
                "description": "返回结果条数，默认 5，最多 15",
                "minimum": 1,
                "maximum": 15,
                "default": DEFAULT_NUM_RESULTS,
            },
            "summary": {
                "type": "boolean",
                "description": "是否用主 LLM 总结搜索结果，默认 true；设为 false 只返回结果列表",
                "default": True,
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}


def execute(query: str, num_results: int = DEFAULT_NUM_RESULTS, summary: bool = True,
            args: str = "", group_id: str = None) -> ToolResult:
    """分发搜索请求到核心实现（命令路径的文本参数走 args）。"""
    query = (query or "").strip() or (args or "").strip()
    if not query:
        return ToolResult(False, "搜索关键词不能为空", error_code="BAD_ARGS")

    try:
        num_results = int(num_results) if num_results else DEFAULT_NUM_RESULTS
    except (TypeError, ValueError):
        num_results = DEFAULT_NUM_RESULTS

    try:
        tool = SearchTool()
        if summary:
            content = tool.search_with_summary(query, num_results, group_id)
            ok = not content.startswith("❌")
        else:
            outcome = tool.browser_search(query, num_results)
            ok = outcome.ok
            content = (
                format_text(outcome)
                if ok
                else f"❌ 搜索失败\n🔍 关键词: {query}\n原因: {outcome.error}"
            )
        return ToolResult(ok, content, error_code=None if ok else "SEARCH_FAILED")
    except Exception as exc:  # noqa: BLE001
        return ToolResult(False, f"搜索失败: {exc}", error_code="SEARCH_FAILED")


def format_text(outcome) -> str:
    """浏览器搜索结果的纯列表文本。"""
    header = (
        f"🔍 关键词: {outcome.query}\n🌐 引擎: {outcome.engine}（浏览器）\n━━━━━━━━━━━━━━\n"
    )
    return header + format_results(outcome.results)


search_tool = Tool(
    name="search",
    description=SEARCH_TOOL_META["description"],
    parameters=SEARCH_TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(
        network_access=True,
        browser_access=True,
        ai_model_access=True,
        side_effect=False,
    ),
    category=SEARCH_TOOL_META["category"],
    aliases=SEARCH_TOOL_META["aliases"],
)

# 元数据导出（纯信息，注册统一走 search_tool 对象）
TOOL_META = SEARCH_TOOL_META
