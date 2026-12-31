"""Search orchestration: the single preset router over storage primitives."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from libref.limits import SEARCH_DEFAULT
from libref.text.embedding import strip_markdown_for_embedding
from libref.text.snippet import make_snippet

PRESETS = ("precise", "balanced", "thorough")


def normalize_preset(preset: str) -> str:
    if preset not in PRESETS:
        raise ValueError(f"unsupported search preset: {preset}")
    return preset


class SearchService:
    """Retrieval orchestration and preset routing; page and mining reads live elsewhere."""

    def __init__(
        self, conn, settings=None, *, vec_store=None, embed=None, rerank=None
    ) -> None:
        from libref.store.vec_store import paired_vector

        self._conn = conn
        self._settings = settings
        self._vec, self._embed = paired_vector(vec_store, embed)
        self._rerank = rerank
        self._api_names_cache: dict[tuple[Any, ...], set[str]] = {}

    def _debug(self):
        from libref.debug import build_debug_collector

        return build_debug_collector(self._settings)

    def search_docs(
        self,
        query: str,
        *,
        library: str | None = None,
        version: str | None = None,
        ecosystem: str | None = None,
        limit: int = SEARCH_DEFAULT,
        tenant_id: str | None = None,
        block_type: str | Sequence[str] | None = None,
        exclude_deprecated: bool = False,
        aligned_only: bool = False,
        min_code_ratio: float | None = None,
    ) -> list[dict[str, Any]]:
        """Exact full-text query: the FTS single path used by the precise preset."""
        from libref.config import setting_or_default
        from libref.store.retriever import (
            alignment_key,
            filter_by_doc_facets,
            fts_search,
        )
        from libref.store.retriever.candidates import _version_ids

        scoped_version_ids = _version_ids(
            self._conn, library, version, ecosystem, tenant_id
        )
        api_names = self._usage_api_names(scoped_version_ids)
        soft_block_type, soft_exclude_deprecated, soft_min_code_ratio = (
            self._apply_usage_intent(
                query,
                version_ids=scoped_version_ids,
                api_names=api_names,
            )
        )
        weights = (
            float(setting_or_default(self._settings, "fts_w_content")),
            float(setting_or_default(self._settings, "fts_w_title")),
            float(setting_or_default(self._settings, "fts_w_url")),
            float(setting_or_default(self._settings, "fts_w_path")),
        )
        radius = int(setting_or_default(self._settings, "snippet_radius"))
        cap = int(setting_or_default(self._settings, "snippet_cap"))
        if tenant_id not in (None, "*") and library is not None and version is not None:
            from libref.services.infra.tenant import (
                is_global,
                resolve_version_id,
                table_has_tenant,
            )

            scoped = not is_global(str(tenant_id)) and (
                table_has_tenant(self._conn, "libraries")
                or table_has_tenant(self._conn, "versions")
            )
            if scoped:
                try:
                    resolve_version_id(
                        self._conn, str(tenant_id), library, version, ecosystem
                    )
                except ValueError:
                    return []
        # Extra picks compensate rows folded away by group dedup below.
        budget = max(limit, min(limit * 5, 500))
        pairs = fts_search(
            self._conn,
            query,
            library=library,
            version=version,
            ecosystem=ecosystem,
            weights=weights,
            budget=budget,
            tenant_id=tenant_id,
        )
        if not pairs:
            return []
        marks = ",".join("?" for _ in pairs)
        from libref.services.infra.tenant import is_global as _is_g
        from libref.services.infra.tenant import table_has_tenant as _has_t

        scoped_doc = (
            tenant_id not in (None, "*")
            and not _is_g(str(tenant_id or ""))
            and _has_t(self._conn, "documents")
        )
        extra = " AND d.tenant_id = ?" if scoped_doc else ""
        extra_params: list[Any] = [str(tenant_id)] if scoped_doc else []
        rows = self._conn.execute(
            "SELECT d.id, d.url, d.content, "
            "json_extract(d.metadata, '$.title') AS title, "
            "json_extract(d.metadata, '$.path') AS path, "
            "l.name AS library, v.version AS version, d.metadata, "
            "d.page_id, d.sort_order "
            "FROM documents d "
            "JOIN versions v ON v.id = d.version_id "
            "JOIN libraries l ON l.id = d.library_id "
            f"WHERE d.id IN ({marks}){extra}",
            [doc_id for doc_id, _ in pairs] + extra_params,
        ).fetchall()
        by_id = {int(r[0]): r for r in rows}
        scores = {doc_id: -score for doc_id, score in pairs}
        ordered = [by_id[i] for i, _ in pairs if i in by_id]
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for r in ordered:
            try:
                meta = json.loads(r[7]) if r[7] else {}
            except ValueError:
                meta = {}
            key = alignment_key(meta, r[1], int(r[0]))
            if key in seen:
                continue
            seen.add(key)
            out.append(
                {
                    "id": r[0],
                    "url": r[1],
                    "score": scores[int(r[0])],
                    "snippet": make_snippet(
                        strip_markdown_for_embedding(r[2]),
                        query,
                        radius=radius,
                        cap=cap,
                    ),
                    "title": r[3],
                    "path": r[4],
                    "library": r[5],
                    "version": r[6],
                    "source_group_id": meta.get("source_group_id", ""),
                    "chunk_id": meta.get("chunk_id", ""),
                    "page_id": r[8],
                    "sort_order": r[9],
                    "span_kind": meta.get("span_kind", "document_range"),
                    "merged_from": list(meta.get("merged_from", []) or []),
                    "overlap_from": meta.get("overlap_from"),
                    "overlap_text": str(meta.get("overlap_text", "") or ""),
                    "chunk_index": int(meta.get("chunk_index", 0) or 0),
                    "total_chunks": max(1, int(meta.get("total_chunks", 1) or 1)),
                    "keywords": list(meta.get("keywords", []) or []),
                    "content_type": meta.get("content_type", "text/markdown"),
                    "entities": list(meta.get("entities", []) or []),
                }
            )
        all_ids = [int(item["id"]) for item in out]
        kept = filter_by_doc_facets(
            self._conn,
            all_ids,
            block_type=block_type,
            exclude_deprecated=exclude_deprecated,
            aligned_only=aligned_only,
            min_code_ratio=min_code_ratio,
        )
        keep_set = set(kept)
        out = [item for item in out if int(item["id"]) in keep_set]
        if (
            soft_block_type
            or soft_min_code_ratio is not None
            or soft_exclude_deprecated
        ):
            soft_kept = set(
                filter_by_doc_facets(
                    self._conn,
                    [int(item["id"]) for item in out],
                    block_type=soft_block_type,
                    exclude_deprecated=soft_exclude_deprecated,
                    min_code_ratio=soft_min_code_ratio,
                )
            )
            for item in out:
                if int(item["id"]) not in soft_kept and float(item["score"]) > 0:
                    item["score"] = float(item["score"]) * 0.5
            out.sort(key=lambda item: float(item["score"]), reverse=True)
        return out[:limit]

    def _usage_api_names(self, version_ids: list[int]) -> set[str]:
        """Share one mined API vocabulary across scoring, expansion and intent filters.

        The vocabulary load scans every mined pattern of the scoped versions
        (and their bound sources), so it is cached per service instance under
        a fingerprint of the profiles, pattern rows and links it was built
        from; a mining refresh changes the fingerprint and rebuilds it.
        """
        from libref.config import setting_or_default
        from libref.store.retriever.features import _bound_source_ids, _mined_api_names

        enabled = (
            float(setting_or_default(self._settings, "usage_coverage_alpha")) > 0
            or int(setting_or_default(self._settings, "usage_expansion_budget")) > 0
            or bool(setting_or_default(self._settings, "usage_intent_filters"))
        )
        if not enabled or not version_ids:
            return set()
        bound = _bound_source_ids(self._conn, version_ids)
        all_vids = sorted(
            {*version_ids, *(src for srcs in bound.values() for src in srcs)}
        )
        marks = ",".join("?" for _ in all_vids)
        profile_sig = self._conn.execute(
            "SELECT count(*), coalesce(max(id), 0),"
            " coalesce(sum(length(coalesce(fingerprint, ''))), 0)"
            f" FROM mining_profiles WHERE version_id IN ({marks})",
            all_vids,
        ).fetchone()
        pattern_sig = self._conn.execute(
            "SELECT count(*), coalesce(max(id), 0) FROM seq_patterns"
            f" WHERE version_id IN ({marks})",
            all_vids,
        ).fetchone()
        doc_marks = ",".join("?" for _ in version_ids)
        link_sig = self._conn.execute(
            "SELECT count(*), coalesce(max(id), 0) FROM doc_api_links"
            f" WHERE version_id IN ({doc_marks})",
            version_ids,
        ).fetchone()
        key = (tuple(all_vids), tuple(profile_sig), tuple(pattern_sig), tuple(link_sig))
        cached = self._api_names_cache.get(key)
        if cached is not None:
            return set(cached)
        names = _mined_api_names(self._conn, version_ids)
        if len(self._api_names_cache) >= 8:
            self._api_names_cache.clear()
        self._api_names_cache[key] = set(names)
        return names

    def _has_usage_facets(self, version_ids: list[int]) -> bool:
        """Avoid filtering a corpus that has no derived document facets at all."""
        if version_ids:
            marks = ",".join("?" for _ in version_ids)
            row = self._conn.execute(
                f"SELECT 1 FROM doc_features WHERE version_id IN ({marks}) LIMIT 1",
                version_ids,
            ).fetchone()
        else:
            row = self._conn.execute("SELECT 1 FROM doc_features LIMIT 1").fetchone()
        return row is not None

    def _apply_usage_intent(
        self,
        query: str,
        *,
        version_ids: list[int],
        api_names: set[str],
    ) -> tuple[str | Sequence[str] | None, bool, float | None]:
        """Automatic intent facets, returned as soft parameters only.

        Explicit caller filters stay hard at the call sites; the inferred
        parameter/example facets never delete documents, they only demote
        mismatches (score penalty in assembly / precise-path reordering).
        """
        from libref.config import setting_or_default
        from libref.mining.scoring import query_api_anchors
        from libref.store.retriever.features import usage_intent_filter_params

        empty: tuple[str | Sequence[str] | None, bool, float | None] = (
            None,
            False,
            None,
        )
        if not bool(setting_or_default(self._settings, "usage_intent_filters")):
            return empty
        if not query_api_anchors(query, api_names):
            return empty
        if not self._has_usage_facets(version_ids):
            return empty
        params = usage_intent_filter_params(query)
        if not params:
            return empty
        return (
            params.get("block_type"),
            bool(params.get("exclude_deprecated")),
            params.get("min_code_ratio"),
        )

    async def search_with_mode(
        self,
        query: str,
        preset: str = "balanced",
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
        debug=None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Route presets: precise keeps the exact full-text path, the others fuse recall.

        Window expansion follows the caller's explicit preference, then the preset, then
        the configuration; an unspecified preference defers to the latter two.
        """
        from libref.store.evidence import pool_texts, script_mismatch, verdict
        from libref.store.retriever import HybridRetriever

        use_preset = normalize_preset(preset)
        from libref.store.retriever.candidates import _version_ids
        from libref.store.retriever.features import usage_expansion_candidates

        scoped_version_ids = _version_ids(
            self._conn, library, version, ecosystem, tenant_id
        )
        api_names = self._usage_api_names(scoped_version_ids)
        if use_preset == "precise":
            results = self.search_docs(
                query,
                library=library,
                version=version,
                ecosystem=ecosystem,
                limit=limit,
                tenant_id=tenant_id,
                block_type=block_type,
                exclude_deprecated=exclude_deprecated,
                aligned_only=aligned_only,
                min_code_ratio=min_code_ratio,
            )
            pool = pool_texts(self._conn, [int(r["id"]) for r in results])
            # The lexical lane cannot answer a query whose script the corpus never
            # uses; the flag marks the downgrade so the benchmark does not score it
            # as a missed retrieval.
            cross_lingual = script_mismatch(query, list(pool.values()))
            status = {
                "degraded": False,
                "reasons": [],
                "fts_count": len(results),
                "vec_count": 0,
                "fused_order": [int(r["id"]) for r in results],
                "rerank_applied": False,
                "cross_lingual": cross_lingual,
                **verdict(
                    query,
                    results,
                    pool,
                    self._settings,
                ),
            }
            debug = debug if debug is not None else self._debug()
            if debug.enabled:
                debug.record("final", [int(r["id"]) for r in results])
                debug.attach(status)
            return results, status
        soft_block_type, soft_exclude_deprecated, soft_min_code_ratio = (
            self._apply_usage_intent(
                query,
                version_ids=scoped_version_ids,
                api_names=api_names,
            )
        )
        if expand_window is not None:
            expand: bool | None = bool(expand_window)
        elif use_preset == "thorough":
            expand = True
        else:
            expand = None
        from libref.config import setting_or_default

        expansion_budget = int(
            setting_or_default(self._settings, "usage_expansion_budget")
        )
        from libref.store.retriever.features import query_usage_intent

        expansion_ids = (
            usage_expansion_candidates(
                self._conn,
                query,
                scoped_version_ids,
                expansion_budget,
                tenant_id=tenant_id,
                api_names=api_names,
            )
            if expansion_budget > 0 and query_usage_intent(query)
            else []
        )
        retriever = HybridRetriever(
            self._conn,
            self._settings,
            vec_store=self._vec,
            embed=self._embed,
            rerank=self._rerank,
            debug=debug if debug is not None else self._debug(),
        )
        return await retriever.search_async(
            query,
            library=library,
            version=version,
            ecosystem=ecosystem,
            limit=limit,
            expand_window=expand,
            tenant_id=tenant_id,
            block_type=block_type,
            exclude_deprecated=exclude_deprecated,
            aligned_only=aligned_only,
            min_code_ratio=min_code_ratio,
            expansion_ids=expansion_ids,
            version_ids=scoped_version_ids,
            api_names=api_names,
            soft_block_type=soft_block_type,
            soft_exclude_deprecated=soft_exclude_deprecated,
            soft_min_code_ratio=soft_min_code_ratio,
        )
