"""Sequential pattern mining orchestration."""

from __future__ import annotations

from libref.services.code.mining_refresh.callset import _load_kept_calls
from libref.services.code.mining_refresh.derived import (
    _clear_derived,
    _delete_not_in,
    _refresh_doc_derived,
    refresh_clusters,
    refresh_facets,
    refresh_feature_tree,
)
from libref.services.code.mining_refresh.induction import _label_table_ready
from libref.services.code.mining_refresh.params import (
    DEFAULT_MAXLEN,
    DEFAULT_MINLEN,
    DEFAULT_MINSUP,
    validate_mining_params,
)


def mine_patterns(
    conn,
    library: str,
    version: str,
    *,
    ecosystem: str | None = None,
    minsup: int = DEFAULT_MINSUP,
    topn: int | None = None,
    maxlen: int = DEFAULT_MAXLEN,
    minlen: int = DEFAULT_MINLEN,
    max_gap: int | None = None,
    include_ambiguous: bool = False,
    include_unconfirmed: bool = False,
    cluster_threshold: float | None = None,
    cluster_min_size: int | None = None,
    resolve_kinds: list[str] | tuple[str, ...] | None = None,
    min_args: int | None = None,
    max_args: int | None = None,
    profile: str | None = None,
    source_roles: list[str] | tuple[str, ...] | None = None,
    relation_kinds: list[str] | tuple[str, ...] | None = None,
    macro_policy: str | None = None,
    tenant_id: str = "default",
) -> list[dict]:
    from libref.config import LibrefSettings

    gap = int(max_gap) if max_gap is not None else int(LibrefSettings().pattern_max_gap)
    validate_mining_params(minsup, maxlen, minlen, topn=topn, max_gap=gap)

    import json as _json

    from libref.mining import PrefixSpan, tied_shape_counts
    from libref.mining import frequency as _freq
    from libref.mining import normalize as _norm
    from libref.mining import scope_key as _scope_key
    from libref.services.registry.libraries import LibraryService

    catalog = LibraryService(conn)
    if ecosystem is not None:
        library_id, version_id = catalog.ensure_library_version(
            library, version, ecosystem
        )
    else:
        library_id, version_id = catalog.ensure_library_version(library, version)
    from libref.services.code.usage_sources import resolve_profile

    resolved_profile = resolve_profile(
        conn,
        version_id=version_id,
        name=profile,
        source_roles=source_roles,
        tenant_id=tenant_id,
    )
    profile_id = int(resolved_profile["id"])
    source_ids = list(resolved_profile.get("source_ids") or [])
    policy = str(macro_policy or resolved_profile.get("macro_policy") or "exclude")
    if policy == "exclude" and "macro" in (relation_kinds or ()):
        policy = "review_only"
    if resolved_profile.get("fingerprint_changed"):
        _clear_derived(conn, version_id, profile_id)
    rows = _load_kept_calls(
        conn,
        version_id,
        include_ambiguous=include_ambiguous,
        include_unconfirmed=include_unconfirmed,
        resolve_kinds=resolve_kinds,
        min_args=min_args,
        max_args=max_args,
        source_ids=source_ids,
        relation_kinds=relation_kinds,
        macro_policy=policy,
        with_lines=gap > 0,
        profile=profile,
    )

    def _refresh_derived() -> dict:
        # One shared call set drives every derived rebuild; no repeated reads.
        nodes = refresh_feature_tree(
            conn, library_id, version_id, rows=rows, profile_id=profile_id
        )
        groups = refresh_clusters(
            conn,
            library_id,
            version_id,
            rows=rows,
            threshold=cluster_threshold,
            min_size=cluster_min_size,
            profile_id=profile_id,
        )
        facets = refresh_facets(
            conn, library_id, version_id, rows=rows, profile_id=profile_id
        )
        if isinstance(facets, dict):
            return {
                "nodes": int(nodes) if isinstance(nodes, int) else 0,
                "groups": int(groups) if isinstance(groups, int) else 0,
                "facets_written": int(facets.get("written", 0)),
                "facets_dropped": int(facets.get("dropped", 0)),
            }
        return {
            "nodes": int(nodes) if isinstance(nodes, int) else 0,
            "groups": int(groups) if isinstance(groups, int) else 0,
            "facets_written": int(facets) if isinstance(facets, int) else 0,
            "facets_dropped": 0,
        }

    if not rows:
        _clear_derived(conn, version_id, profile_id)
        conn.commit()
        return []
    groups: dict[str, list[tuple[int, int, int, int, str, str]]] = {}
    for row in rows:
        callee = str(row[0])
        key = str(row[10]) or _scope_key(str(row[1]), row[2])
        raw_args = row[13]
        try:
            parsed_args = _json.loads(raw_args) if raw_args else []
        except ValueError:
            parsed_args = [raw_args]
        from libref.mining import mask_call_shape as _mask_call_shape

        shape = _mask_call_shape(
            callee, parsed_args if isinstance(parsed_args, list) else [parsed_args]
        )
        line = int(row[14]) if gap > 0 else int(row[5])
        groups.setdefault(key, []).append(
            (line, int(row[7]), int(row[6]), int(row[4]), callee, shape)
        )
    assembled = []
    for items in groups.values():
        ordered = sorted(items)
        assembled.append(
            (
                [item[4] for item in ordered],
                [item[0] for item in ordered],
                [(item[4], item[5]) for item in ordered],
            )
        )
    cleaned: list[tuple[list[str], list[int], list[tuple[str, str]]]] = []
    for names, lines, shapes in assembled:
        names = [name for name in names if name]
        if len(names) < 2:
            continue
        if len(names) > 1000:
            names, lines, shapes = names[:1000], lines[:1000], shapes[:1000]
        cleaned.append((names, lines, shapes))
    str_seqs = [names for names, _lines, _shapes in cleaned]
    positions = [lines for _names, lines, _shapes in cleaned]
    shape_counts = tied_shape_counts(
        [pair for _names, _lines, shapes in cleaned for pair in shapes]
    )

    def _empty() -> list[dict]:
        _clear_derived(conn, version_id, profile_id)
        _refresh_derived()
        conn.commit()
        _refresh_doc_derived(conn, library, version, profile, tenant_id, ecosystem)
        return []

    if not str_seqs:
        return _empty()
    if topn is not None:
        ranked = _freq.exact_counts([n for seq in str_seqs for n in seq])
        allowed = _freq.top_exact_names(ranked, topn)
        kept = [
            ([n for n in names if n in allowed], lines, shapes)
            for names, lines, shapes in cleaned
        ]
        cleaned = [(names, lines, shapes) for names, lines, shapes in kept if names]
        str_seqs = [names for names, _lines, _shapes in cleaned]
        positions = [lines for _names, lines, _shapes in cleaned]
        shape_counts = tied_shape_counts(
            [pair for _names, _lines, shapes in cleaned for pair in shapes]
        )
        if not str_seqs:
            return _empty()
    table = _norm.build_table([n for seq in str_seqs for n in seq])
    reverse = _norm.reverse_table(table)
    db = _norm.encode_sequences(str_seqs, table)
    miner = PrefixSpan(db, max_gap=gap, positions=positions if gap > 0 else None)
    miner.minlen = minlen
    miner.maxlen = maxlen
    mined = miner.frequent(minsup, closed=True)
    results: list[dict] = []
    wanted: list[str] = []
    batch: list[tuple] = []
    for support, pattern in mined or []:
        names = _norm.decode_pattern(list(pattern), reverse)
        payload = _json.dumps(names, ensure_ascii=False)
        wanted.append(payload)
        batch.append((library_id, version_id, profile_id, payload, int(support)))
        results.append(
            {
                "pattern": names,
                "support": int(support),
                "is_closed": 1,
                "shape_audit": {name: shape_counts.get(name, {}) for name in names},
            }
        )
    if batch:
        conn.executemany(
            "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
            " support, is_closed) VALUES(?, ?, ?, ?, ?, 1)"
            " ON CONFLICT(profile_id, pattern) DO UPDATE SET support=excluded.support,"
            " is_closed=1",
            batch,
        )
    _delete_not_in(conn, "seq_patterns", version_id, profile_id, "pattern", wanted)
    if _label_table_ready(conn):
        _delete_not_in(
            conn, "pattern_labels", version_id, profile_id, "pattern", wanted
        )
    _refresh_derived()
    conn.commit()
    _refresh_doc_derived(conn, library, version, profile, tenant_id, ecosystem)
    results.sort(key=lambda r: (-r["support"], r["pattern"]))
    return results
