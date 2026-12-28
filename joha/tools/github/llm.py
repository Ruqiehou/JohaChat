"""LLM 适配器 —— 复用 joha 当前 chat provider。

替代原插件自带的 OpenAI 客户端（原 llm.py 需要单独配 base_url/api_key/model）。
对外保持原接口：LLMClient.generate / LLMClient.generate_stream / LLMClient.from_config。
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


class LLMClient:
    """把 joha 的 LLM 能力包装成 github 工具群使用的接口。

    走 joha 当前激活的 chat provider（config.json 的 chat-llm.active_provider），
    不做人设注入，不启用工具调用；也支持在 github.json 里显式指定 llm_provider / model。
    """

    def __init__(self, provider_name: str = "", model: str = "") -> None:
        self._provider_name = provider_name
        self._model = model

    @classmethod
    def from_config(cls, config: dict) -> LLMClient:
        """从 github 配置字典构建（只取 provider/model 名称）。"""
        cfg = config if isinstance(config, dict) else {}
        return cls(
            provider_name=str(cfg.get("llm_provider") or ""),
            model=str(cfg.get("model") or ""),
        )

    # ── 内部：解析 provider 并取客户端 ──

    def _resolve_provider(self) -> dict | None:
        from joha.config.config_manager import config

        if self._provider_name:
            for p in config.get_llm_providers(role="chat"):
                if p.get("name") == self._provider_name and not p.get("disabled", False):
                    return p
            logger.warning(
                "[GitHub] 指定的 llm_provider=%s 不存在或已禁用，回退当前活跃 provider",
                self._provider_name,
            )
        return config.get_active_provider(role="chat")

    def _build_client(self):
        from joha.ai.clients import create_client_from_provider

        provider = self._resolve_provider()
        if not provider:
            raise RuntimeError("没有可用的 chat LLM provider（请检查 config.json 的 chat-llm）")
        if self._model:
            provider = dict(provider)
            provider["model"] = self._model
        return create_client_from_provider(provider, enable_tools=False, disable_thinking=True)

    # ── 对外接口 ──

    async def generate(
        self,
        prompt: str,
        system_prompt: str = "",
        model: str = "",
        json_mode: bool = False,
        **kwargs: Any,
    ) -> str:
        """单次调用，返回文本。json_mode=True 时补充只输出 JSON 的指令。"""
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if json_mode:
            messages.append({
                "role": "system",
                "content": "只输出合法 JSON，不要 Markdown 代码块包裹，不要输出 JSON 之外的内容。",
            })
        messages.append({"role": "user", "content": prompt})

        client = self._build_client()
        text = await client.call_with_context_async(
            messages=messages,
            temperature=kwargs.get("temperature", 0.7),
            max_tokens=kwargs.get("max_tokens", 4096),
            user_id=kwargs.get("user_id"),
            group_id=kwargs.get("group_id"),
        )
        return text or ""

    async def generate_stream(self, messages: list[dict[str, Any]], model: str = "", **kwargs: Any):
        """流式接口（保持原插件签名）：逐块 yield (chunk_type, text)。

        joha 底层客户端目前只返回完整文本，这里按单块 content 事件返回，
        调用方（agent_loop）照常拼接即可。
        """
        client = self._build_client()
        text = await client.call_with_context_async(
            messages=messages,
            temperature=kwargs.get("temperature", 0.7),
            max_tokens=kwargs.get("max_tokens", 4096),
            user_id=kwargs.get("user_id"),
            group_id=kwargs.get("group_id"),
        )
        if text:
            yield "content", text
