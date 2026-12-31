"""Document feature filters, query-anchored mining reads and alignment keys."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Sequence
from typing import Any

from libref.mining.scoring import query_api_anchors
from libref.store.retriever.candidates import _profile_id_by_version

_PARAM_CUE_RE = re.compile(
    r"(?:参数|形参|参数列表|\b(?:param|params|parameter|parameters|arg|args|argument|arguments|signature)\b)",
    re.IGNORECASE,
)
_EXAMPLE_CUE_RE = re.compile(
    r"(?:示例|例子|用法|样例|\b(?:example|examples|sample|samples|usage|snippet)\b)",
    re.IGNORECASE,
)
USAGE_INTENT_BLOCK_TYPES = ("params", "example")
USAGE_INTENT_CODE_RATIO = 0.2


def query_usage_intent(query: str) -> bool:
    """Whether the query asks for parameters or a usage example.

    Mining scoring and expansion are usage-demonstration signals: they only
    describe code that shows an API being used, so they are gated on this
    intent instead of firing for every anchored mention. A bare ``code``
    mention is not an example request and never qualifies.
    """
    text = query or ""
    return bool(_PARAM_CUE_RE.search(text) or _EXAMPLE_CUE_RE.search(text))


def usage_intent_filter_params(query: str) -> dict[str, Any]:
    """Facet filter parameters for parameter/example query intent."""
    if not _PARAM_CUE_RE.search(query or "") and not _EXAMPLE_CUE_RE.search(
        query or ""
    ):
        return {}
    return {
        "block_type": USAGE_INTENT_BLOCK_TYPES,
        "min_code_ratio": USAGE_INTENT_CODE_RATIO,
        "exclude_deprecated": True,
    }


def filter_by_doc_facets(
    conn: sqlite3.Connection,
    doc_ids: list[int],
    *,
    block_type: str | Sequence[str] | None = None,
    exclude_deprecated: bool = False,
    aligned_only: bool = False,
    min_code_ratio: float | None = None,
) -> list[int]:
    """Apply document-derived filters after fusion, before rerank and assembly.

    block_type and min_code_ratio are alternative content criteria: a document
    satisfies the content filter if it matches either one. Deprecated exclusion
    and alignment narrow the resulting set further.
    """
    if not doc_ids or not (
        block_type or min_code_ratio is not None or exclude_deprecated or aligned_only
    ):
        return doc_ids
    marks = ",".join("?" for _ in doc_ids)
    content_keep: set[int] | None = None
    if block_type:
        kinds = (block_type,) if isinstance(block_type, str) else tuple(block_type)
        kind_marks = ",".join("?" for _ in kinds)
        rows = conn.execute(
            "SELECT DISTINCT document_id FROM doc_features WHERE document_id IN ("
            + marks
            + ") AND facet='block_type' AND json_extract(value, '$.kind') IN ("
            + kind_marks
            + ")",
            [*doc_ids, *kinds],
        ).fetchall()
        content_keep = {int(row[0]) for row in rows}
    if min_code_ratio is not None:
        rows = conn.execute(
            "SELECT DISTINCT document_id FROM doc_features WHERE document_id IN ("
            + marks
            + ") AND facet='code_ratio'"
            " AND CAST(json_extract(value, '$.details.value') AS REAL) >= ?",
            [*doc_ids, float(min_code_ratio)],
        ).fetchall()
        code_keep = {int(row[0]) for row in rows}
        content_keep = code_keep if content_keep is None else (content_keep | code_keep)
    keep: set[int] = set(doc_ids) if content_keep is None else content_keep
    if exclude_deprecated:
        rows = conn.execute(
            "SELECT DISTINCT document_id FROM doc_features WHERE document_id IN ("
            + marks
            + ") AND facet='deprecated' AND json_extract(value, '$.details.value')=1",
            doc_ids,
        ).fetchall()
        keep -= {int(row[0]) for row in rows}
    if aligned_only:
        rows = conn.execute(
            "SELECT DISTINCT document_id FROM doc_api_links WHERE document_id IN ("
            + marks
            + ") AND match_kind IN ('symbol', 'signature')",
            doc_ids,
        ).fetchall()
        keep &= {int(row[0]) for row in rows}
    return [doc for doc in doc_ids if doc in keep]


def doc_feature_annotations(
    conn: sqlite3.Connection,
    vids: list[int],
    doc_ids: list[int],
    *,
    max_items: int = 5,
) -> dict[int, list[str]]:
    """Collect derived facts for post-rank result enhancement; never a score input."""
    if not vids or not doc_ids or max_items <= 0:
        return {}
    version_marks = ",".join("?" for _ in vids)
    doc_marks = ",".join("?" for _ in doc_ids)
    params = [*vids, *doc_ids]
    out: dict[int, list[str]] = {int(doc_id): [] for doc_id in doc_ids}
    rows = conn.execute(
        "SELECT document_id, facet, value FROM doc_features"
        f" WHERE version_id IN ({version_marks})"
        f" AND document_id IN ({doc_marks})"
        " AND facet IN ('block_type', 'deprecated', 'code_ratio')"
        " ORDER BY document_id, facet",
        params,
    ).fetchall()
    for doc_id, facet, raw in rows:
        try:
            value = json.loads(raw) if raw else {}
        except TypeError, ValueError:
            continue
        doc = int(doc_id)
        if facet == "block_type" and value.get("kind") == "example":
            out.setdefault(doc, []).append("block: example")
        elif facet == "deprecated" and value.get("details", {}).get("value"):
            out.setdefault(doc, []).append("status: deprecated")
        elif facet == "code_ratio":
            ratio = float(value.get("details", {}).get("value") or 0)
            if ratio > 0:
                out.setdefault(doc, []).append(f"code ratio: {ratio:.2f}")
    link_rows = conn.execute(
        "SELECT l.document_id, ae.qualified_name FROM doc_api_links l"
        " JOIN api_entities ae ON ae.id=l.api_entity_id"
        f" WHERE l.version_id IN ({version_marks})"
        f" AND l.document_id IN ({doc_marks})"
        " AND l.match_kind IN ('symbol', 'signature')"
        " ORDER BY l.document_id, ae.qualified_name LIMIT 500",
        params,
    ).fetchall()
    by_doc: dict[int, list[str]] = {}
    for doc_id, name in link_rows:
        names = by_doc.setdefault(int(doc_id), [])
        if str(name) not in names:
            names.append(str(name))
    for doc_id, names in by_doc.items():
        out.setdefault(doc_id, []).append("aligned: " + ", ".join(names[:max_items]))
    clusters = _cluster_sets(conn, vids)
    member_rows = conn.execute(
        "SELECT version_id, document_id, api_entity_id FROM doc_api_links"
        f" WHERE version_id IN ({version_marks})"
        f" AND document_id IN ({doc_marks})"
        " AND match_kind IN ('symbol', 'signature')",
        params,
    ).fetchall()
    entity_names = dict(
        conn.execute(
            "SELECT id, qualified_name FROM api_entities"
            f" WHERE version_id IN ({version_marks})",
            vids,
        ).fetchall()
    )
    for version_id, doc_id, entity_id in member_rows:
        name = str(entity_names.get(int(entity_id)) or "")
        if not name:
            continue
        related = [
            member
            for members in clusters.get(int(version_id), [])
            if name in members
            for member in members
            if member != name
        ][:max_items]
        if related:
            out.setdefault(int(doc_id), []).append(
                "related: " + ", ".join(sorted(related))
            )
    return {doc: items[:max_items] for doc, items in out.items() if items}


def alignment_key(meta: dict[str, Any] | None, url: str | None, doc_id: int) -> str:
    """Cross-path alignment key: document section first, chunk id next, entity as fallback.

    Section-first keeps twin chunks from both lanes together while unrelated
    sections sharing one entity no longer collapse each other.
    """
    data = meta or {}
    group = str(data.get("source_group_id") or "").strip()
    if group:
        return f"s:{url or ''}\x00{group}"
    chunk_id = str(data.get("chunk_id") or "").strip()
    if chunk_id:
        return f"c:{chunk_id}"
    entities = data.get("entities") or []
    if entities:
        first = str(entities[0]).strip()
        if first:
            return f"e:{first}"
    return f"c:{doc_id}"


def _bound_source_ids(
    conn: sqlite3.Connection, version_ids: list[int]
) -> dict[int, list[int]]:
    """Entity-source versions bound to each queried version, one hop only."""
    if not version_ids:
        return {}
    marks = ",".join("?" for _ in version_ids)
    rows = conn.execute(
        "SELECT doc_version_id, source_version_id FROM entity_source_bindings"
        f" WHERE doc_version_id IN ({marks})",
        version_ids,
    ).fetchall()
    out: dict[int, list[int]] = {}
    for doc_vid, source_vid in rows:
        bucket = out.setdefault(int(doc_vid), [])
        if int(source_vid) not in bucket:
            bucket.append(int(source_vid))
    return out


def _mining_profile_map(
    conn: sqlite3.Connection, version_ids: list[int]
) -> dict[int, list[int]]:
    """Mining profiles readable for each queried version, keyed by that version.

    A version contributes its own usage profile; a bound entity-source version
    contributes all of its profiles under the document version's key, so code
    side patterns and clusters answer document queries whose version row never
    carried them.
    """
    if not version_ids:
        return {}
    out: dict[int, list[int]] = {}
    for vid, pid in _profile_id_by_version(conn, version_ids).items():
        out.setdefault(vid, []).append(pid)
    bound = _bound_source_ids(conn, version_ids)
    source_vids = sorted({src for srcs in bound.values() for src in srcs})
    if source_vids:
        marks = ",".join("?" for _ in source_vids)
        by_version: dict[int, list[int]] = {}
        for vid, pid in conn.execute(
            f"SELECT version_id, id FROM mining_profiles WHERE version_id IN ({marks})",
            source_vids,
        ).fetchall():
            by_version.setdefault(int(vid), []).append(int(pid))
        for doc_vid, srcs in bound.items():
            bucket = out.setdefault(doc_vid, [])
            for src in srcs:
                for pid in by_version.get(src, []):
                    if pid not in bucket:
                        bucket.append(pid)
    return out


def _linked_api_names(
    conn: sqlite3.Connection, version_ids: list[int], *, min_confidence: float = 0.0
) -> set[str]:
    """Qualified names of APIs that documents of these versions actually link to."""
    if not version_ids:
        return set()
    marks = ",".join("?" for _ in version_ids)
    return {
        str(row[0])
        for row in conn.execute(
            "SELECT DISTINCT ae.qualified_name FROM doc_api_links l"
            " JOIN api_entities ae ON ae.id = l.api_entity_id"
            f" WHERE l.version_id IN ({marks}) AND l.confidence >= ?",
            [*version_ids, min_confidence],
        ).fetchall()
    }


def _is_qualified_member(name: str) -> bool:
    return "." in name or "::" in name or "/" in name


def _mined_api_names(conn: sqlite3.Connection, version_ids: list[int]) -> set[str]:
    """Qualified API names occurring in mined patterns or clusters for the versions.

    Names mined on the queried versions themselves are taken as-is. Names from
    a bound entity-source version pass a guardrail instead: they must already
    be linked from these versions' documents or carry a qualified separator,
    so ordinary words from source-side patterns cannot become query anchors.
    """
    if not version_ids:
        return set()
    own = set(_profile_id_by_version(conn, version_ids).values())
    profile_map = _mining_profile_map(conn, version_ids)
    flat = {pid for pids in profile_map.values() for pid in pids}
    if not flat:
        return set()

    def _names(profile_ids: set[int]) -> set[str]:
        if not profile_ids:
            return set()
        marks = ",".join("?" for _ in profile_ids)
        found: set[str] = set()
        for (raw,) in conn.execute(
            f"SELECT pattern FROM seq_patterns WHERE profile_id IN ({marks})",
            tuple(profile_ids),
        ).fetchall():
            try:
                members = json.loads(raw)
            except ValueError:
                continue
            found.update(str(member) for member in members)
        for (member,) in conn.execute(
            f"SELECT member FROM api_clusters WHERE profile_id IN ({marks})",
            tuple(profile_ids),
        ).fetchall():
            found.add(str(member))
        return found

    names = _names(own)
    source_names = _names(flat - own)
    linked = _linked_api_names(conn, version_ids)
    if source_names:
        names.update(
            name
            for name in source_names
            if name in linked or _is_qualified_member(name)
        )
    # Confidently linked names are vocabulary in their own right: the entity
    # need not appear in any mined pattern for a query naming it to anchor.
    names.update(_linked_api_names(conn, version_ids, min_confidence=0.6))
    return names


def usage_expansion_candidates(
    conn: sqlite3.Connection,
    query: str,
    version_ids: list[int],
    budget: int,
    *,
    tenant_id: str | None = None,
    api_names: set[str] | None = None,
) -> list[int]:
    """Documents aligned to pattern companions or cluster peers of query APIs."""
    if budget <= 0 or not version_ids:
        return []
    names = _mined_api_names(conn, version_ids) if api_names is None else api_names
    if not names:
        return []
    anchors = query_api_anchors(query, names)
    if not anchors:
        return []
    anchor_set = set(anchors)
    profile_ids = {
        pid for pids in _mining_profile_map(conn, version_ids).values() for pid in pids
    }
    if not profile_ids:
        return []
    p_marks = ",".join("?" for _ in profile_ids)
    like_sql, like_params = _pattern_anchor_filter(anchor_set)
    companions: set[str] = set()
    for (raw,) in conn.execute(
        f"SELECT pattern FROM seq_patterns WHERE profile_id IN ({p_marks}){like_sql}",
        (*profile_ids, *like_params),
    ).fetchall():
        try:
            members = set(json.loads(raw))
        except ValueError:
            continue
        if members & anchor_set:
            companions.update(members - anchor_set)
    a_marks = ",".join("?" for _ in anchor_set)
    cluster_rows = conn.execute(
        "SELECT c.cluster_id, c.member FROM api_clusters c"
        f" WHERE c.profile_id IN ({p_marks})"
        " AND EXISTS (SELECT 1 FROM api_clusters a"
        " WHERE a.profile_id = c.profile_id AND a.cluster_id = c.cluster_id"
        f" AND a.member IN ({a_marks}))",
        (*profile_ids, *anchor_set),
    ).fetchall()
    clusters: dict[int, set[str]] = {}
    for cid, member in cluster_rows:
        clusters.setdefault(int(cid), set()).add(str(member))
    for members in clusters.values():
        if members & anchor_set:
            companions.update(members - anchor_set)
    if not companions:
        return []
    v_marks = ",".join("?" for _ in version_ids)
    c_marks = ",".join("?" for _ in companions)
    from libref.services.infra.tenant import is_global, table_has_tenant

    scoped = (
        tenant_id not in (None, "*")
        and not is_global(str(tenant_id or ""))
        and table_has_tenant(conn, "documents")
    )
    tenant_join = ""
    query_params: list[Any] = []
    if scoped:
        tenant_join = " JOIN documents d ON d.id = l.document_id AND d.tenant_id = ?"
        query_params.append(str(tenant_id))
    query_params.extend([*version_ids, *companions, budget])
    rows = conn.execute(
        "SELECT l.document_id, COUNT(DISTINCT ae.qualified_name) AS hits"
        " FROM doc_api_links l"
        " JOIN api_entities ae ON ae.id = l.api_entity_id"
        + tenant_join
        + f" WHERE l.version_id IN ({v_marks})"
        + f" AND ae.qualified_name IN ({c_marks})"
        " GROUP BY l.document_id"
        " ORDER BY hits DESC, l.document_id LIMIT ?",
        query_params,
    ).fetchall()
    return [int(row[0]) for row in rows]


def _pattern_anchor_filter(wanted: set[str]) -> tuple[str, list[str]]:
    """SQL-side prefilter keeping only pattern rows that mention an anchor.

    Pattern payloads are JSON lists, so a quoted-substring LIKE matches member
    names exactly enough for a prefilter; the Python-side intersection stays
    authoritative. Non-ASCII anchors skip the filter because JSON encoding
    escapes them.
    """
    if not wanted or any(ord(ch) > 127 for name in wanted for ch in name):
        return "", []
    clauses = []
    params: list[str] = []
    for name in sorted(wanted):
        escaped = name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("pattern LIKE ? ESCAPE '\\'")
        params.append(f'%"{escaped}"%')
    return " AND (" + " OR ".join(clauses) + ")", params


def _pattern_supports(
    conn: sqlite3.Connection,
    version_ids: list[int],
    wanted: set[str] | None = None,
) -> dict[int, list[tuple[list[str], int]]]:
    """Pattern supports keyed by queried version, including bound source patterns."""
    if not version_ids:
        return {}
    profile_map = _mining_profile_map(conn, version_ids)
    owner_of = {pid: owner for owner, pids in profile_map.items() for pid in pids}
    if not owner_of:
        return {}
    marks = ",".join("?" for _ in owner_of)
    like_sql, like_params = _pattern_anchor_filter(wanted or set())
    rows = conn.execute(
        "SELECT profile_id, pattern, support FROM seq_patterns "
        f"WHERE profile_id IN ({marks}){like_sql}",
        (*owner_of, *like_params),
    ).fetchall()
    out: dict[int, list[tuple[list[str], int]]] = {}
    for pid, raw, support in rows:
        try:
            names = json.loads(raw)
        except ValueError:
            continue
        if wanted and not set(names).intersection(wanted):
            continue
        out.setdefault(owner_of[int(pid)], []).append((names, int(support)))
    for vid in list(out):
        out[vid].sort(key=lambda item: (-item[1], item[0]))
        del out[vid][500:]
    return out


def _cluster_sets(
    conn: sqlite3.Connection,
    version_ids: list[int],
    wanted: set[str] | None = None,
) -> dict[int, list[set[str]]]:
    """Cluster member sets keyed by queried version, including bound source clusters."""
    if not version_ids:
        return {}
    profile_map = _mining_profile_map(conn, version_ids)
    owner_of = {pid: owner for owner, pids in profile_map.items() for pid in pids}
    if not owner_of:
        return {}
    marks = ",".join("?" for _ in owner_of)
    params: list[Any] = list(owner_of)
    anchor_sql = ""
    if wanted:
        a_marks = ",".join("?" for _ in wanted)
        anchor_sql = (
            " AND EXISTS (SELECT 1 FROM api_clusters a"
            " WHERE a.profile_id = c.profile_id AND a.cluster_id = c.cluster_id"
            f" AND a.member IN ({a_marks}))"
        )
        params.extend(sorted(wanted))
    rows = conn.execute(
        "SELECT c.profile_id, c.cluster_id, c.member FROM api_clusters c"
        f" WHERE c.profile_id IN ({marks}){anchor_sql}",
        params,
    ).fetchall()
    grouped: dict[tuple[int, int, int], set[str]] = {}
    for pid, cid, member in rows:
        key = (owner_of[int(pid)], int(pid), int(cid))
        grouped.setdefault(key, set()).add(str(member))
    out: dict[int, list[set[str]]] = {}
    for (vid, _, _), members in grouped.items():
        out.setdefault(vid, []).append(members)
    return out
