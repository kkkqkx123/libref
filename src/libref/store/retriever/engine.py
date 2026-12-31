"""Hybrid retrieval orchestration."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

from libref.limits import SEARCH_DEFAULT
from libref.store.retriever.assembly import Assembly
from libref.store.retriever.candidates import (
    _current_vids,
    _fts_candidates,
    _vec_search_scoped,
    _vec_search_versions,
    _version_ids,
)
from libref.store.retriever.features import filter_by_doc_facets
from libref.store.retriever.fusion import (
    Fusion,
    _collapse_duplicates,
    _cross_lingual_miss,
)

__all__ = ["HybridRetriever", "build_retriever"]


class HybridRetriever(Assembly, Fusion):
    def __init__(
        self,
        conn,
        settings=None,
        *,
        vec_store=None,
        embed=None,
        rerank=None,
        debug=None,
    ) -> None:
        from libref.store.vec_store import paired_vector

        self._conn = conn
        self._settings = settings
        self._vec, self._embed = paired_vector(vec_store, embed)
        self._rerank = rerank
        self._debug = debug

    async def search_async(
        self,
        query: str,
        *,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int = SEARCH_DEFAULT,
        expand_window: bool | None = None,
        tenant_id: str | None = None,
        block_type: str | Sequence[str] | None = None,
        exclude_deprecated: bool = False,
        aligned_only: bool = False,
        min_code_ratio: float | None = None,
        expansion_ids: list[int] | None = None,
        min_pool: int = 0,
        version_ids: list[int] | None = None,
        api_names: set[str] | None = None,
        soft_block_type: str | Sequence[str] | None = None,
        soft_exclude_deprecated: bool = False,
        soft_min_code_ratio: float | None = None,
        soft_penalty: float = 0.5,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Hybrid retrieval, returning results plus a status map with degraded reasons and road counts.

        Window expansion follows the configuration unless the caller states a preference.
        """
        from libref.config import setting_or_default
        from libref.store.evidence import pool_texts, verdict

        if not query.strip():
            raise ValueError("query is empty")
        if limit <= 0:
            raise ValueError("limit must be positive")
        degraded = False
        reasons: list[str] = []
        candidate_floor = int(
            setting_or_default(self._settings, "rerank_candidate_limit")
        )
        candidate_mult = int(setting_or_default(self._settings, "candidate_multiplier"))
        recall_budget = max(candidate_mult * limit, candidate_floor)
        if (
            block_type
            or min_code_ratio is not None
            or exclude_deprecated
            or aligned_only
        ):
            recall_budget *= candidate_mult
        assemble_mult = int(setting_or_default(self._settings, "assemble_multiplier"))
        assemble_min = int(setting_or_default(self._settings, "assemble_min"))
        assemble_window = max(assemble_mult * limit, assemble_min)
        need = recall_budget
        weights = (
            float(setting_or_default(self._settings, "fts_w_content")),
            float(setting_or_default(self._settings, "fts_w_title")),
            float(setting_or_default(self._settings, "fts_w_url")),
            float(setting_or_default(self._settings, "fts_w_path")),
        )
        fts_ids = _fts_candidates(
            self._conn,
            query,
            library,
            version,
            ecosystem,
            need,
            weights=weights,
            tenant_id=tenant_id,
        )
        vec_ids: list[int] = []
        scoped_vids = (
            version_ids
            if version_ids is not None
            else _version_ids(self._conn, library, version, ecosystem, tenant_id)
        )
        vids = scoped_vids
        if (
            api_names is None
            and scoped_vids
            and float(setting_or_default(self._settings, "usage_coverage_alpha")) > 0
        ):
            from libref.store.retriever.features import _mined_api_names

            api_names = _mined_api_names(self._conn, scoped_vids)
        api_names = api_names or set()
        max_versions = int(setting_or_default(self._settings, "retrieval_max_versions"))
        if self._vec is not None and self._embed is not None and bool(vids):
            vids, drift_skipped = _current_vids(self._conn, self._settings, vids)
            if drift_skipped:
                degraded = True
                reasons.append("version_drift")
            if vids:
                try:
                    [query_vec] = await self._embed([query])
                except Exception:  # noqa: BLE001 -- vector failure marks degraded, fall back to FTS-only
                    degraded = True
                    reasons.append("vector_error")
                    query_vec = []
                if query_vec is not None and len(query_vec):
                    if len(vids) == 1:
                        try:
                            vec_ids = [
                                doc_id
                                for doc_id, _ in _vec_search_scoped(
                                    self._vec,
                                    query_vec,
                                    k=need,
                                    version_id=vids[0],
                                    tenant_id=tenant_id,
                                )
                            ]
                        except Exception:  # noqa: BLE001 -- vector failure marks degraded, fall back to FTS-only
                            degraded = True
                            reasons.append("vector_error")
                            vec_ids = []
                    else:
                        scoped = vids
                        if len(scoped) > max_versions:
                            scoped = scoped[:max_versions]
                            degraded = True
                            reasons.append("version_capped")
                        try:
                            # One pass over the whole version set replaces one
                            # pass per version; backends without the entry fall
                            # back to the fan-out below.
                            pooled_hits = await asyncio.to_thread(
                                _vec_search_versions,
                                self._vec,
                                query_vec,
                                k=need,
                                version_ids=scoped,
                                tenant_id=tenant_id,
                            )
                            if pooled_hits is None:
                                grouped = await asyncio.gather(
                                    *(
                                        asyncio.to_thread(
                                            _vec_search_scoped,
                                            self._vec,
                                            query_vec,
                                            k=need,
                                            version_id=vid,
                                            tenant_id=tenant_id,
                                        )
                                        for vid in scoped
                                    )
                                )
                                ranked: list[tuple[float, int]] = [
                                    (float(score), int(doc_id))
                                    for hits in grouped
                                    for doc_id, score in hits
                                ]
                                ranked.sort(key=lambda kv: (kv[0], kv[1]), reverse=True)
                                ordered = [doc_id for _, doc_id in ranked]
                            else:
                                ordered = [int(doc_id) for doc_id, _ in pooled_hits]
                        except Exception:  # noqa: BLE001 -- vector failure marks degraded, fall back to FTS-only
                            degraded = True
                            reasons.append("vector_error")
                            vec_ids = []
                        else:
                            seen_ids: set[int] = set()
                            merged: list[int] = []
                            for doc_id in ordered:
                                if doc_id in seen_ids:
                                    continue
                                seen_ids.add(doc_id)
                                merged.append(doc_id)
                                if len(merged) >= need:
                                    break
                            vec_ids = merged
        # Expansion competes for a bounded share of the existing recall budget
        # instead of relying on unused full-text slots, which are normally zero.
        candidates = [int(d) for d in dict.fromkeys(expansion_ids or [])]
        fts_floor = min(len(fts_ids), max(1, recall_budget // 2))
        expansion = candidates[: max(0, recall_budget - fts_floor)]
        fts_in_pool = fts_ids[: max(0, recall_budget - len(expansion))]
        fts_in_pool_set = set(fts_in_pool)
        recall_ids = fts_in_pool + [d for d in expansion if d not in fts_in_pool_set]
        fused = self._rrf(recall_ids, vec_ids)
        fused_order = list(fused)
        fused = _collapse_duplicates(self._conn, fused)
        pre_filter_fused = fused
        filtered = filter_by_doc_facets(
            self._conn,
            fused,
            block_type=block_type,
            exclude_deprecated=exclude_deprecated,
            aligned_only=aligned_only,
            min_code_ratio=min_code_ratio,
        )
        filter_survivors = len(filtered) if filtered != pre_filter_fused else None
        if min_pool and len(pre_filter_fused) >= min_pool and len(filtered) < min_pool:
            fused = pre_filter_fused
        else:
            fused = filtered
        # Automatic intent facets soften instead of deleting: mismatching
        # documents stay in the pool with a score penalty at assembly time.
        # Explicit caller filters above remain hard and unchanged.
        soft_keep: set[int] | None = None
        if (
            soft_block_type
            or soft_min_code_ratio is not None
            or soft_exclude_deprecated
        ):
            soft_keep = set(
                filter_by_doc_facets(
                    self._conn,
                    list(fused),
                    block_type=soft_block_type,
                    exclude_deprecated=soft_exclude_deprecated,
                    min_code_ratio=soft_min_code_ratio,
                )
            )
        cross_lingual = _cross_lingual_miss(query, fts_ids, vec_ids)
        if self._debug is not None:
            self._debug.record("fts", fts_ids)
            self._debug.record("vec", vec_ids)
            if expansion:
                self._debug.record("expansion", expansion)
            self._debug.record("fused", fused_order)
            if filter_survivors is not None:
                self._debug.record("filter", fused)
        if not fused:
            status = self._status(
                degraded,
                reasons,
                fts_ids,
                vec_ids,
                fused_order,
                False,
                verdict(query, [], {}),
                cross_lingual,
                expansion_count=len(expansion),
                filter_survivors=filter_survivors,
            )
            if self._debug is not None:
                self._debug.record("final", [])
                self._debug.attach(status)
            return [], status
        # Every result the caller receives must have passed the rerank head;
        # when the requested limit exceeds the configured top_n, widen the head
        # instead of silently returning an un-reranked tail.
        rerank_top_n = int(setting_or_default(self._settings, "rerank_top_n"))
        rerank_window = min(assemble_window, max(rerank_top_n, limit))
        fused, rerank_scores, rerank_failed = await self._apply_rerank(
            query,
            fused,
            window=rerank_window,
            top_n=None,
        )
        rerank_applied = bool(rerank_scores)
        if rerank_failed:
            degraded = True
            reasons.append("rerank_error")
        if self._debug is not None and rerank_scores:
            self._debug.record(
                "rerank",
                [
                    d
                    for d, _ in sorted(
                        rerank_scores.items(), key=lambda kv: kv[1], reverse=True
                    )
                ],
                scores=rerank_scores,
            )
        expand = (
            bool(setting_or_default(self._settings, "retriever_expand_window"))
            if expand_window is None
            else bool(expand_window)
        )
        radius = int(setting_or_default(self._settings, "retriever_window_radius"))
        results, window_ok = self._postprocess(
            query,
            fused[:assemble_window],
            recall_ids,
            vec_ids,
            expand_window=expand,
            window_radius=int(radius),
            rerank_scores=rerank_scores,
            version_ids=scoped_vids,
            api_names=api_names,
            soft_keep=soft_keep,
            soft_penalty=soft_penalty,
        )
        if not window_ok:
            degraded = True
            reasons.append("window_error")
        status = self._status(
            degraded,
            reasons,
            fts_ids,
            vec_ids,
            fused_order,
            rerank_applied,
            verdict(
                query,
                results[:limit],
                pool_texts(self._conn, fused[:assemble_window]),
                self._settings,
            ),
            cross_lingual,
            expansion_count=len(expansion),
            filter_survivors=filter_survivors,
        )
        if self._debug is not None:
            self._debug.record("final", [int(r["id"]) for r in results[:limit]])
            self._debug.attach(status)
        return results[:limit], status


def build_retriever(settings, conn, *, vec_store=None, embed=None, rerank=None):
    """Build a hybrid retriever from settings; degrades to FTS-only when vectors are missing."""
    return HybridRetriever(
        conn, settings, vec_store=vec_store, embed=embed, rerank=rerank
    )
