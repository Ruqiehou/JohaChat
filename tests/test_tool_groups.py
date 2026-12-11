"""工具注册表测试：工具群归组、可用性收紧、群聊限定工具。"""
import asyncio
import importlib

from joha.tools.base import Tool, ToolPolicy, ToolResult

registry_mod = importlib.import_module("joha.runtime.tool_registry")
ToolRegistry = registry_mod.ToolRegistry


def _tool(name, group="", category="general", enabled=True, aliases=None, policy=None):
    return Tool(
        name=name,
        description=f"{name} 描述",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        handler=lambda **kwargs: ToolResult(True, f"{name}-ok"),
        policy=policy,
        category=category,
        aliases=aliases or [],
        enabled=enabled,
        group=group,
    )


def _registry(tools, enabled_tools=None, disabled_categories=None):
    reg = ToolRegistry(tools_dir="")
    for tool in tools:
        reg.register_unified_tool(tool)

    availability = (enabled_tools, set(disabled_categories or []))
    reg._tool_availability_config = lambda: availability  # type: ignore[assignment]
    return reg


def test_get_groups_groups_tools_by_subdir():
    reg = _registry([
        _tool("wordcloud", group="analysis"),
        _tool("group_summary", group="analysis"),
        _tool("search", group="search"),
        _tool("checkin"),
    ])

    groups = reg.get_groups()

    assert groups["analysis"] == ["wordcloud", "group_summary"]
    assert groups["search"] == ["search"]
    assert groups[""] == ["checkin"]


def test_get_by_group_returns_registration_order():
    reg = _registry([
        _tool("a", group="g1"),
        _tool("b", group="g2"),
        _tool("c", group="g1"),
    ])

    assert [t.name for t in reg.get_by_group("g1")] == ["a", "c"]
    assert reg.get_by_group("missing") == []


def test_enabled_tools_whitelist_limits_get_all_tools():
    reg = _registry(
        [_tool("keep"), _tool("drop")],
        enabled_tools=["keep"],
    )

    assert list(reg.get_all_tools()) == ["keep"]


def test_disabled_tool_dispatch_reports_unavailable():
    reg = _registry([_tool("hidden", enabled=False)])

    assert asyncio.run(reg.dispatch("/hidden", group_id="1")) == "工具不可用: hidden"


def test_disabled_category_blocks_dispatch():
    reg = _registry(
        [_tool("wc", category="analysis")],
        disabled_categories=["analysis"],
    )

    assert asyncio.run(reg.dispatch("/wc", group_id="1")) == "工具不可用: wc"


def test_group_only_tool_rejected_without_group_id():
    tool = _tool("summary", policy=ToolPolicy(requires_group_id=True))
    reg = _registry([tool])

    assert asyncio.run(reg.dispatch("/summary")) == "该工具仅限群聊使用。"
    assert asyncio.run(reg.dispatch("/summary", group_id="123")) == "summary-ok"


def test_dispatch_tool_uses_same_availability_rules():
    reg = _registry([_tool("one"), _tool("two", enabled=False)], enabled_tools=["one"])

    assert asyncio.run(reg.dispatch_tool("one", {}, group_id="1")) == "one-ok"
    assert asyncio.run(reg.dispatch_tool("two", {}, group_id="1")) == "工具不可用: two"


def test_chinese_bare_word_still_triggers_tool():
    """开源版保留中文裸词触发：注册中文别名后直接发中文即可。"""
    reg = _registry([_tool("wordcloud", group="analysis", aliases=["词云"])])

    assert asyncio.run(reg.dispatch("词云", group_id="1")) == "wordcloud-ok"
