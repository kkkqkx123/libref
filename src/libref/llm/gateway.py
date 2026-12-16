"""Unified assembly, blueprint llm-suite-gateway; resilience state shared per endpoint, used by both short commands and long-running services."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from libref.config import LibrefSettings

from libref.config import setting_or_default
from libref.llm.chat import ChatClient, ChatConfig, ChatFn, ChatResult, ChatStreamFn
from libref.llm.embeddings import EmbeddingClient, EmbeddingConfig, EmbedFn
from libref.llm.rerank import RerankClient, RerankConfig, RerankFn
from libref.llm.resilience import CircuitBreaker, RateLimiter, Resilience
from libref.llm.retry import RetryAttempt, RetryPolicy


class LlmGateway:
    """Long-lived unified assembly point, sharing breaker/rate-limiter per endpoint address.

    Error-prone assembly decisions are confined to each config's bridging method; this layer only maps fields and shares state.
    """

    def __init__(
        self,
        settings: LibrefSettings,
        *,
        on_retry: Callable[[RetryAttempt], None] | None = None,
        breaker_kwargs: dict[str, Any] | None = None,
        rate_per_sec: float | None = None,
        burst: int | None = None,
        proxy: str | None = None,
        mounts: dict | None = None,
    ) -> None:
        self._settings = settings
        self._on_retry = on_retry
        self._breaker_kwargs = (
            breaker_kwargs
            if breaker_kwargs is not None
            else {
                "failure_threshold": int(
                    setting_or_default(settings, "llm_circuit_failure_threshold")
                ),
                "cooldown": float(
                    setting_or_default(settings, "llm_circuit_cooldown_seconds")
                ),
            }
        )
        self._rate = (
            rate_per_sec
            if rate_per_sec is not None
            else setting_or_default(settings, "llm_rate_per_sec")
        )
        self._burst = (
            burst
            if burst is not None
            else int(setting_or_default(settings, "llm_burst"))
        )
        self._retry_policy = RetryPolicy(
            max_retries=int(setting_or_default(settings, "llm_max_retries")),
            base_delay=float(
                setting_or_default(settings, "llm_retry_base_delay_seconds")
            ),
        )
        self._proxy = proxy
        self._mounts = mounts
        self._shared: dict[str, Resilience] = {}

    def resilience_for(self, base: str) -> Resilience:
        """Get the shared protections for this endpoint; when no rate limit is configured, only the breaker is shared."""
        key = base.rstrip("/")
        slot = self._shared.get(key)
        if slot is None:
            limiter = (
                RateLimiter(self._rate, self._burst) if self._rate is not None else None
            )
            slot = Resilience(
                limiter=limiter, breaker=CircuitBreaker(**self._breaker_kwargs)
            )
            self._shared[key] = slot
        return slot

    def embed_fn(
        self, transport: httpx.AsyncBaseTransport | None = None
    ) -> EmbedFn | None:
        """Embed function; returns None without a key, caller falls back to pure full-text."""
        config = EmbeddingConfig.from_settings(self._settings)
        if config is None:
            return None
        client = EmbeddingClient(
            base=config.base,
            api_key=config.api_key,
            model=config.model,
            dim=config.dim,
            timeout=config.timeout,
            batch_size=config.batch_size,
            preprocessor=config.preprocessor,
            retry_policy=self._retry_policy,
            on_retry=self._on_retry,
            resilience=self.resilience_for(config.base),
            proxy=self._proxy,
            mounts=self._mounts,
        )
        if transport is None:
            return client.encode
        owned_transport = transport

        async def embed(texts: list[str]) -> list[list[float]]:
            async with httpx.AsyncClient(
                timeout=config.timeout,
                transport=owned_transport,
            ) as c:
                return await client.encode(texts, client=c)

        return embed

    def rerank_fn(
        self, transport: httpx.AsyncBaseTransport | None = None
    ) -> RerankFn | None:
        """Rerank function; returns None when not enabled, no model, or no key."""
        config = RerankConfig.from_settings(self._settings)
        if config is None:
            return None
        client = RerankClient(
            base=config.base,
            api_key=config.api_key,
            model=config.model,
            timeout=config.timeout,
            truncate=config.truncate,
            retry_policy=self._retry_policy,
            on_retry=self._on_retry,
            resilience=self.resilience_for(config.base),
            proxy=self._proxy,
            mounts=self._mounts,
        )
        if transport is None:
            return client.score
        owned_transport = transport

        async def rerank(
            query: str, documents: list[str], top_n: int | None = None
        ) -> list[tuple[int, float]]:
            async with httpx.AsyncClient(
                timeout=config.timeout,
                transport=owned_transport,
            ) as c:
                return await client.score(query, documents, top_n, client=c)

        return rerank

    def _chat_client(self) -> ChatClient | None:
        config = ChatConfig.from_settings(self._settings)
        if config is None:
            return None
        return ChatClient(
            base=config.base,
            api_key=config.api_key,
            model=config.model,
            timeout=config.timeout,
            enable_thinking=config.enable_thinking,
            retry_policy=self._retry_policy,
            on_retry=self._on_retry,
            resilience=self.resilience_for(config.base),
            proxy=self._proxy,
            mounts=self._mounts,
        )

    def chat_fn(
        self, transport: httpx.AsyncBaseTransport | None = None
    ) -> ChatFn | None:
        """Chat function; returns None when not enabled, no model, or no key."""
        client = self._chat_client()
        if client is None:
            return None
        if transport is None:
            return client.complete
        owned_transport = transport
        timeout = self._settings.chat_timeout

        async def chat(messages: list[dict[str, str]]) -> str:
            async with httpx.AsyncClient(
                timeout=timeout,
                transport=owned_transport,
            ) as c:
                return await client.complete(messages, client=c)

        return chat

    def chat_result_fn(
        self, transport: httpx.AsyncBaseTransport | None = None
    ) -> Callable[[list[dict[str, str]]], Awaitable[ChatResult]] | None:
        """Chat function returning the full ChatResult (text + usage); same gating as chat_fn."""
        client = self._chat_client()
        if client is None:
            return None
        if transport is None:
            return client.complete_result
        owned_transport = transport
        timeout = self._settings.chat_timeout

        async def chat_result(messages: list[dict[str, str]]) -> ChatResult:
            async with httpx.AsyncClient(
                timeout=timeout,
                transport=owned_transport,
            ) as c:
                return await client.complete_result(messages, client=c)

        return chat_result

    def chat_stream_fn(
        self, transport: httpx.AsyncBaseTransport | None = None
    ) -> ChatStreamFn | None:
        """Streaming chat function; returns None when not enabled, no model, or no key."""
        client = self._chat_client()
        if client is None:
            return None
        if transport is None:
            return client.stream
        owned_transport = transport
        timeout = self._settings.chat_timeout

        async def stream(
            messages: list[dict[str, str]],
        ) -> AsyncIterator[str]:
            async with httpx.AsyncClient(
                timeout=timeout,
                transport=owned_transport,
            ) as c:
                async for chunk in client.stream(messages, client=c):
                    yield chunk

        return stream
