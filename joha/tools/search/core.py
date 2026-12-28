"""
搜索引擎工具核心逻辑 —— 全程浏览器（Playwright）渲染后从 DOM 提取结果。

- 默认引擎 Bing，失败时依次回退百度、DuckDuckGo HTML 版
- 不依赖 ddgs / 第三方搜索 API，也不再弹出用户本地浏览器窗口
- 结果为结构化列表（标题 / 链接 / 摘要），可选用主 LLM 做总结
"""
from __future__ import annotations

import asyncio
import contextlib
import urllib.parse
from dataclasses import dataclass, field

from joha.config.logger import tprint

DEFAULT_NUM_RESULTS = 5
MAX_NUM_RESULTS = 15
DEFAULT_TIMEOUT_MS = 20000
# 回退引擎超时更短，避免主引擎不可用时整体等待过久
FALLBACK_TIMEOUT_MS = 12000

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

# 引擎定义：url 模板 + 结果项 / 标题链接 / 摘要 的 CSS 选择器
ENGINES: dict[str, dict[str, object]] = {
    "bing": {
        "url": "https://www.bing.com/search?q={q}",
        "item": "li.b_algo",
        "link": "h2 a",
        "snippet": ".b_caption p, .b_lineclamp2, .b_lineclamp3, .b_lineclamp4, p",
    },
    "baidu": {
        "url": "https://www.baidu.com/s?wd={q}",
        "item": "div.result, div.c-container",
        "link": "h3 a",
        "snippet": ".c-abstract, .c-span-last, span[class*='content-right']",
        "redirect": True,
    },
    "duckduckgo": {
        "url": "https://html.duckduckgo.com/html/?q={q}",
        "item": ".result, .web-result",
        "link": "a.result__a, a.result-link",
        "snippet": ".result__snippet",
    },
}
ENGINE_ORDER = ("bing", "baidu", "duckduckgo")


@dataclass
class SearchResult:
    """单条搜索结果"""

    title: str
    url: str
    snippet: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"title": self.title, "url": self.url, "snippet": self.snippet}


@dataclass
class SearchOutcome:
    """一次搜索的结构化结果"""

    ok: bool
    query: str
    engine: str = ""
    results: list[SearchResult] = field(default_factory=list)
    error: str = ""


def _clean(text: str) -> str:
    return " ".join((text or "").split())


def _normalize_url(raw: str) -> str:
    """还原搜索引擎跳转链接中的真实地址（duckduckgo 的 //duckduckgo.com/l/?uddg=...）。"""
    url = (raw or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return url
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        target = urllib.parse.parse_qs(parsed.query).get("uddg")
        if target:
            return target[0]
    return url


def _resolve_redirect(url: str) -> str:
    """还原百度跳转链接的真实地址；失败或目标不安全时原样返回。"""
    try:
        import requests

        headers = {"User-Agent": _USER_AGENT}
        resp = requests.head(
            url, headers=headers, allow_redirects=True, timeout=5,
        )
        final = resp.url
        if final == url:
            resp = requests.get(
                url, headers=headers, allow_redirects=True, timeout=5, stream=True,
            )
            final = resp.url
        resp.close()
        if not final or final == url:
            return url
        from joha.tools.url_safety import validate_public_http_url

        ok, _ = validate_public_http_url(final)
        return final if ok else url
    except Exception:  # noqa: BLE001 - 解析失败不影响结果可用性
        return url


def format_results(results: list[SearchResult]) -> str:
    """把结果列表格式化为可读文本。"""
    if not results:
        return "未找到相关结果"
    lines: list[str] = []
    for index, item in enumerate(results, 1):
        lines.append(f"{index}. {item.title or '无标题'}")
        if item.url:
            lines.append(f"   🔗 {item.url}")
        if item.snippet:
            lines.append(f"   📝 {item.snippet[:200]}")
        lines.append("")
    return "\n".join(lines).strip()


def summarize_with_ai(query: str, content: str, group_id: str | None = None) -> str:
    """使用主 LLM 对搜索内容做总结；失败返回以 ❌ 开头的说明。"""
    try:
        from joha.ai.generator import generator

        prompt = (
            "你是一个专业的信息总结助手。请根据以下搜索结果，为用户的问题提供简洁、准确的总结。\n\n"
            f"用户问题：{query}\n\n"
            f"搜索结果内容：\n{content[:3000]}\n\n"
            "要求：\n"
            "1. 用简洁清晰的语言概括核心信息\n"
            "2. 突出重点内容和关键事实，多个观点分别列出\n"
            "3. 只依据上面提供的搜索结果，不要编造\n"
            "4. 保持客观中立，不添加个人观点\n"
            "5. 控制在 300 字以内，使用中文\n\n"
            "总结："
        )
        response = generator.chat_sync(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=600,
            group_id=group_id,
        )
        return response.strip() if response else "❌ AI 未返回有效内容"
    except Exception as e:  # noqa: BLE001
        return f"❌ AI 总结失败: {e}"


class SearchTool:
    """浏览器搜索引擎工具（Playwright 渲染 + DOM 提取）"""

    def __init__(self, timeout_ms: int = DEFAULT_TIMEOUT_MS):
        self.engine = "bing"
        self.timeout_ms = int(timeout_ms)

    # ---------- 公共入口 ----------

    def search(self, query: str, num_results: int = DEFAULT_NUM_RESULTS) -> str:
        """执行搜索并返回格式化文本（兼容旧调用）。"""
        outcome = self.browser_search(query, num_results)
        if not outcome.ok:
            return f"搜索失败: {outcome.error}"
        return format_results(outcome.results)

    def browser_search(self, query: str,
                       num_results: int = DEFAULT_NUM_RESULTS) -> SearchOutcome:
        """浏览器模式：逐个引擎尝试，返回结构化结果。"""
        query = (query or "").strip()
        if not query:
            return SearchOutcome(ok=False, query=query, error="搜索关键词不能为空")
        try:
            wanted = int(num_results or DEFAULT_NUM_RESULTS)
        except (TypeError, ValueError):
            wanted = DEFAULT_NUM_RESULTS
        num_results = max(1, min(MAX_NUM_RESULTS, wanted))

        errors: list[str] = []
        for index, engine in enumerate(ENGINE_ORDER):
            timeout = self.timeout_ms if index == 0 else FALLBACK_TIMEOUT_MS
            outcome = self._search_with_engine(engine, query, num_results, timeout)
            if outcome.ok and outcome.results:
                return outcome
            errors.append(f"{engine}: {outcome.error or '未提取到结果'}")
            tprint("debug", f"[搜索] {engine} 无结果，尝试下一个引擎")

        return SearchOutcome(
            ok=False, query=query, error="；".join(errors) or "未提取到结果",
        )

    def search_with_summary(self, query: str, num_results: int = DEFAULT_NUM_RESULTS,
                            group_id: str | None = None) -> str:
        """浏览器搜索 + AI 总结，返回可直接展示的文本。"""
        outcome = self.browser_search(query, num_results)
        if not outcome.ok:
            return f"❌ 搜索失败\n🔍 关键词: {query}\n原因: {outcome.error}"

        body = format_results(outcome.results)
        header = f"🔍 关键词: {query}\n🌐 引擎: {outcome.engine}（浏览器）\n━━━━━━━━━━━━━━\n"
        summary = summarize_with_ai(query, body, group_id)
        if summary.startswith("❌"):
            return f"{header}{body}\n\n⚠️ AI 总结失败: {summary[1:].strip()}"
        return f"{header}🤖 AI 总结\n{summary}\n\n📄 搜索结果\n{body}"

    # 兼容旧接口名：现在 api 模式同样走浏览器
    def api_search(self, query: str, num_results: int = DEFAULT_NUM_RESULTS) -> str:
        outcome = self.browser_search(query, num_results)
        if not outcome.ok:
            raise RuntimeError(outcome.error)
        return format_results(outcome.results)

    def browser_search_with_ai_summary(self, query: str,
                                       group_id: str | None = None) -> str:
        return self.search_with_summary(query, DEFAULT_NUM_RESULTS, group_id)

    # ---------- 内部实现 ----------

    def _search_with_engine(self, engine: str, query: str, num_results: int,
                            timeout_ms: int | None = None) -> SearchOutcome:
        spec = ENGINES.get(engine)
        if not spec:
            return SearchOutcome(ok=False, query=query, engine=engine, error="未知引擎")

        url = str(spec["url"]).format(q=urllib.parse.quote(query))
        try:
            from joha.tools.url_safety import validate_public_http_url

            ok, reason = validate_public_http_url(url)
            if not ok:
                return SearchOutcome(ok=False, query=query, engine=engine, error=reason)
        except Exception:  # noqa: BLE001 - 校验失败不阻断搜索
            pass

        try:
            results = _run_browser_search(
                url=url,
                item_selector=str(spec["item"]),
                link_selector=str(spec["link"]),
                snippet_selector=str(spec["snippet"]),
                num_results=num_results,
                timeout_ms=int(timeout_ms or self.timeout_ms),
                resolve_redirect=bool(spec.get("redirect")),
            )
        except ImportError as e:
            return SearchOutcome(ok=False, query=query, engine=engine, error=str(e))
        except Exception as e:  # noqa: BLE001
            return SearchOutcome(ok=False, query=query, engine=engine, error=str(e))

        return SearchOutcome(ok=bool(results), query=query, engine=engine, results=results)


def _run_browser_search(url: str, item_selector: str, link_selector: str,
                        snippet_selector: str, num_results: int,
                        timeout_ms: int, resolve_redirect: bool = False) -> list[SearchResult]:
    """在独立事件循环中用 Playwright 打开搜索页并提取结果。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass  # 当前线程没有事件循环，可以直接 asyncio.run
    else:
        raise RuntimeError("当前线程已有事件循环，无法启动浏览器搜索")
    results = asyncio.run(
        _browser_search_async(
            url, item_selector, link_selector, snippet_selector, num_results, timeout_ms,
        )
    )
    if resolve_redirect:
        for item in results:
            if "baidu.com/link?" in item.url:
                item.url = _resolve_redirect(item.url)
    return results


async def _browser_search_async(url: str, item_selector: str, link_selector: str,
                                snippet_selector: str, num_results: int,
                                timeout_ms: int) -> list[SearchResult]:
    try:
        from playwright.async_api import async_playwright
    except ImportError as e:
        raise ImportError(
            "缺少 Playwright 依赖，请运行: pip install playwright && playwright install chromium"
        ) from e

    results: list[SearchResult] = []
    seen: set[str] = set()
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            context = await browser.new_context(
                viewport={"width": 1366, "height": 900},
                user_agent=_USER_AGENT,
                locale="zh-CN",
            )
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            with contextlib.suppress(Exception):
                await page.wait_for_selector(item_selector, timeout=timeout_ms)

            items = await page.query_selector_all(item_selector)
            for item in items:
                if len(results) >= num_results:
                    break
                link = await item.query_selector(link_selector)
                if link is None:
                    continue
                href = _normalize_url(await link.get_attribute("href") or "")
                if not href.startswith(("http://", "https://")) or href in seen:
                    continue
                seen.add(href)
                title = _clean(await link.inner_text())
                if not title:
                    title = _clean(await link.get_attribute("title") or "")
                if not title:
                    heading = await item.query_selector("h2, h3")
                    if heading is not None:
                        title = _clean(await heading.inner_text())
                if not title:
                    continue
                snippet = ""
                snippet_el = await item.query_selector(snippet_selector)
                if snippet_el is not None:
                    snippet = _clean(await snippet_el.inner_text())
                results.append(SearchResult(title=title, url=href, snippet=snippet))
        finally:
            await browser.close()
    return results
