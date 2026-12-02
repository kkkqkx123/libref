"""Grounded question answering: preset retrieval plus cited generation."""

from __future__ import annotations

import asyncio
from typing import Any

from libref.llm.chat import ChatFn, build_chat_fn
from libref.llm.errors import LlmConfigError
from libref.services.docs.answer_materials import (
    apply_total_budget,
    build_citations,
    build_messages,
    filter_citations_by_answer,
)


def _run_coro(coro):
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is not None:
        holder: dict[str, Any] = {}

        def _target() -> None:
            holder["result"] = asyncio.run(coro)

        import threading

        worker = threading.Thread(target=_target, daemon=True)
        worker.start()
        worker.join()
        return holder["result"]
    return asyncio.run(coro)


def _empty_answer(degraded: bool, reasons: list[str]) -> dict[str, Any]:
    """No usable evidence: the caller must not pay for a generation call."""
    return {
        "answer": "",
        "citations": [],
        "degraded": degraded,
        "reasons": reasons,
        "model": "",
        "confidence": "low",
        "cited_ids": [],
    }


def _meter_llm_usage(
    conn, settings, completion: str, usage: dict[str, int] | None, prompt_chars: int
) -> None:
    """Accumulate llm token usage for the authenticated principal; best effort only.

    Provider usage wins when present; otherwise tokens are estimated at ~4 chars/token
    and the estimate source is marked in the metrics counter.
    """
    if not bool(getattr(settings, "quota_enabled", False)):
        return
    try:
        from libref.services.infra import metrics as _metrics
        from libref.services.infra import quota as _quota
        from libref.services.infra.auth import current_principal

        principal = current_principal.get()
        if principal is None:
            return
        if usage and (usage.get("prompt_tokens") or usage.get("completion_tokens")):
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            completion_tokens = int(usage.get("completion_tokens") or 0)
            source = "provider"
        else:
            prompt_tokens = max(1, prompt_chars // 4)
            completion_tokens = max(1, len(completion) // 4)
            source = "estimate"
        tenant_id = str(principal.tenant_id or "default")
        _quota.add_usage(
            conn,
            tenant_id=tenant_id,
            principal_id=principal.id,
            resource="llm_prompt_tokens",
            amount=prompt_tokens,
            window_type="day",
        )
        _quota.add_usage(
            conn,
            tenant_id=tenant_id,
            principal_id=principal.id,
            resource="llm_completion_tokens",
            amount=completion_tokens,
            window_type="day",
        )
        _metrics.incr(
            f"llm_tokens_total{{source={source}}}", prompt_tokens + completion_tokens
        )
    except Exception:  # noqa: BLE001, S110 — metering must never break answering
        pass


def _gate_principal_id() -> int | None:
    try:
        from libref.services.infra.auth import current_principal

        principal = current_principal.get()
        return None if principal is None else principal.id
    except Exception:  # noqa: BLE001 — quota gating must never break imports
        return None


def _gate_tenant_id() -> str:
    try:
        from libref.services.infra.auth import current_principal

        principal = current_principal.get()
        return "default" if principal is None else str(principal.tenant_id or "default")
    except Exception:  # noqa: BLE001 — quota gating must never break imports
        return "default"


def _pattern_labels(
    conn, settings, results, library, version, ecosystem, preset, tenant_id=None
):
    """Pick up to three mined labels overlapping the recalled entities; precise stays mining-free.

    Channel order is document retrieval first, then exact-only mining reads.
    Labels are display-only and share the retrieval reuse gate: low-reuse
    archives contribute no labels for question answering.
    """
    if preset == "precise":
        return []
    entities = {str(e) for r in results for e in (r.get("entities") or []) if e}
    if not entities:
        return []
    from libref.services.code.mining_read import MiningReadService

    reader = MiningReadService(conn, settings)
    try:
        health = reader.mining_health(
            library=library, version=version, ecosystem=ecosystem, tenant_id=tenant_id
        )
    except Exception:  # noqa: BLE001 -- missing derived tables mean no labels
        return []
    try:
        from libref.mining.scoring import capped_alpha

        gate = float(capped_alpha(1.0, float(health.get("reusability", 0.0) or 0.0)))
    except Exception:  # noqa: BLE001 -- an unreadable health signal disables labels
        gate = 0.0
    if gate <= 0.02:
        return []
    candidates = reader.list_labels(
        library=library,
        version=version,
        ecosystem=ecosystem,
        limit=20,
        tenant_id=tenant_id,
    )
    ranked = sorted(
        enumerate(candidates),
        key=lambda kv: (
            -len(
                (set(kv[1].get("pattern") or []) | set(kv[1].get("related_apis") or []))
                & entities
            ),
            kv[0],
        ),
    )
    return [item for _, item in ranked[:3]]


async def answer_query_async(
    conn,
    settings,
    query: str,
    *,
    library: str | None = None,
    version: str | None = None,
    ecosystem: str | None = None,
    limit: int = 5,
    vec_store=None,
    embed=None,
    rerank=None,
    chat: ChatFn | None = None,
    preset: str = "balanced",
    tenant_id: str | None = None,
    block_type: str | None = None,
    exclude_deprecated: bool = False,
    aligned_only: bool = False,
    debug=None,
) -> dict[str, Any]:
    """Retrieve candidates then generate an answer grounded in those materials."""
    from libref.services.docs.search import SearchService, normalize_preset
    from libref.store.document_store import DocumentStore

    if not query.strip():
        raise ValueError("query is empty")
    if limit <= 0:
        raise ValueError("limit must be positive")
    use_preset = normalize_preset(preset)
    answer_chat = chat if chat is not None else build_chat_fn(settings)
    if answer_chat is None:
        raise LlmConfigError("chat is not enabled: enable chat and set an api key")
    # Prefer the usage-returning variant so token metering uses provider numbers.
    answer_chat_result = None
    if chat is None and bool(getattr(settings, "quota_enabled", False)):
        from libref.services.factory import build_gateway

        answer_chat_result = build_gateway(settings).chat_result_fn()
    from libref.debug import build_debug_collector

    debug = debug if debug is not None else build_debug_collector(settings)
    search = SearchService(
        conn, settings, vec_store=vec_store, embed=embed, rerank=rerank
    )
    results, status = await search.search_with_mode(
        query,
        use_preset,
        library=library,
        version=version,
        ecosystem=ecosystem,
        limit=limit,
        expand_window=False,
        tenant_id=tenant_id,
        block_type=block_type,
        exclude_deprecated=exclude_deprecated,
        aligned_only=aligned_only,
        debug=debug,
    )
    degraded = bool(status.get("degraded", False))
    reasons = list(status.get("reasons", []) or [])
    if not results:
        payload = _empty_answer(degraded, reasons)
        if debug.enabled:
            debug.attach(payload)
        return payload
    # Weak candidates are still returned to a search caller, but generating an answer
    # from them costs a call and invites a fabricated citation; abstaining is the answer.
    if status["evidence"] == "none":
        payload = _empty_answer(degraded, [*reasons, "low_evidence"])
        if debug.enabled:
            debug.attach(payload)
        return payload
    rows = DocumentStore(conn).get_documents([int(r["id"]) for r in results])
    full_by_id = {int(r["id"]): str(r.get("content") or "") for r in rows}
    if any(int(r["id"]) not in full_by_id for r in results):
        degraded = True
        reasons.append("material_missing")
    per_limit = int(settings.material_limit)
    kept, bodies, omitted = apply_total_budget(
        results, full_by_id, per_limit, int(settings.answer_total_budget)
    )
    if not kept:
        payload = _empty_answer(degraded, reasons)
        if debug.enabled:
            debug.attach(payload)
        return payload
    labels = _pattern_labels(
        conn, settings, kept, library, version, ecosystem, use_preset, tenant_id
    )
    messages = build_messages(
        query, kept, bodies, per_limit, omitted=omitted, labels=labels
    )
    prompt_chars = sum(len(str(m.get("content") or "")) for m in messages)
    if answer_chat_result is not None:
        # Quota gate before paying for generation; over-limit degrades to retrieval-only.
        from libref.services.infra import quota as _quota

        decision = _quota.check(
            conn,
            tenant_id=_gate_tenant_id(),
            principal_id=_gate_principal_id(),
            resource="llm_prompt_tokens",
            cost=max(1, prompt_chars // 4),
            settings=settings,
        )
        if not decision.allowed:
            from libref.services.infra import metrics as _metrics

            _metrics.incr("quota_denied_total{resource=llm_tokens}")
            payload = _empty_answer(True, [*reasons, "llm_quota_exceeded"])
            if debug.enabled:
                debug.attach(payload)
            return payload
        result = await answer_chat_result(messages)
        answer = result.text
        _meter_llm_usage(conn, settings, answer, dict(result.usage or {}), prompt_chars)
    else:
        prompt_chars_for_estimate = prompt_chars
        answer = await answer_chat(messages)
        _meter_llm_usage(conn, settings, answer, None, prompt_chars_for_estimate)
    cited_results, cited = filter_citations_by_answer(kept, answer)
    result_payload = {
        "answer": answer,
        "citations": build_citations(cited_results),
        "degraded": degraded,
        "reasons": list(dict.fromkeys(reasons)),
        "model": settings.chat_model,
        "confidence": "high" if cited else "low",
        "cited_ids": [int(r["id"]) for r in cited_results],
    }
    if debug.enabled:
        kept_ids = {int(r["id"]) for r in kept}
        cited_set = {int(r["id"]) for r in cited_results}
        debug.record(
            "materials",
            [int(r["id"]) for r in results],
            scores={
                int(r["id"]): (
                    "cited"
                    if int(r["id"]) in cited_set
                    else "kept"
                    if int(r["id"]) in kept_ids
                    else "omitted"
                )
                for r in results
            },
        )
        debug.attach(result_payload)
    return result_payload


def answer_query(
    conn,
    settings,
    query: str,
    *,
    library: str | None = None,
    version: str | None = None,
    ecosystem: str | None = None,
    limit: int = 5,
    vec_store=None,
    embed=None,
    rerank=None,
    chat: ChatFn | None = None,
    preset: str = "balanced",
    tenant_id: str | None = None,
    block_type: str | None = None,
    exclude_deprecated: bool = False,
    aligned_only: bool = False,
    debug=None,
) -> dict[str, Any]:
    """Synchronous entry for command-line use."""
    return _run_coro(
        answer_query_async(
            conn,
            settings,
            query,
            library=library,
            version=version,
            ecosystem=ecosystem,
            limit=limit,
            vec_store=vec_store,
            embed=embed,
            rerank=rerank,
            chat=chat,
            preset=preset,
            tenant_id=tenant_id,
            block_type=block_type,
            exclude_deprecated=exclude_deprecated,
            aligned_only=aligned_only,
            debug=debug,
        )
    )
