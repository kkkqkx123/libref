"""Sequential pattern mining orchestration."""

from __future__ import annotations

from typing import Any

from libref.mining import pattern_hash as _pattern_hash
from libref.services.code.mining_refresh.callset import (
    _load_kept_calls,
    apply_source_caps,
    filter_low_quality_rows,
)
from libref.services.code.mining_refresh.dedup import (
    build_dedup_groups,
    dedup_key,
)
from libref.services.code.mining_refresh.derived import (
    _clear_derived,
    _delete_not_in,
    _refresh_doc_derived,
    refresh_clusters,
    refresh_facets,
    refresh_feature_tree,
)
from libref.services.code.mining_refresh.params import (
    DEFAULT_MAXLEN,
    DEFAULT_MINLEN,
    DEFAULT_MINSUP,
    validate_mining_params,
)


def _language_for(path: str) -> str:
    """Caller-file suffix mapped to a mining language, unknown when absent."""
    from libref.astminer.config import config_for_suffix

    suffix = "." + str(path or "").rpartition(".")[2] if "." in str(path or "") else ""
    if not suffix:
        return "unknown"
    cfg = config_for_suffix(suffix.lower())
    return cfg.name if cfg else "unknown"


def _write_run_stats(
    conn,
    *,
    version_id: int,
    profile_id: int,
    fingerprint: str,
    truncated: dict,
    dedup: dict,
    tenant_id: str,
) -> None:
    """Upsert the per-profile mining run report bound to the profile fingerprint."""
    import json as _json

    conn.execute(
        "INSERT INTO mining_run_stats(profile_id, version_id, fingerprint,"
        " truncated, dedup, tenant_id) VALUES(?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(profile_id) DO UPDATE SET version_id=excluded.version_id,"
        " fingerprint=excluded.fingerprint, truncated=excluded.truncated,"
        " dedup=excluded.dedup, tenant_id=excluded.tenant_id,"
        " updated_at=datetime('now')",
        (
            int(profile_id),
            int(version_id),
            str(fingerprint or ""),
            _json.dumps(truncated, ensure_ascii=False, sort_keys=True),
            _json.dumps(dedup, ensure_ascii=False, sort_keys=True),
            str(tenant_id),
        ),
    )


def _write_dedup_map(
    conn,
    *,
    version_id: int,
    profile_id: int,
    groups: dict,
    tenant_id: str,
) -> None:
    """Rebuild the profile-scoped dedup map alongside the derived tables."""
    import json as _json

    conn.execute(
        "DELETE FROM mining_dedup_map WHERE version_id=? AND profile_id=?",
        (int(version_id), int(profile_id)),
    )
    rows = []
    for key, group in groups.items():
        members = group.get("members") or []
        rows.append(
            (
                int(profile_id),
                int(version_id),
                str(key),
                str((group.get("representative") or {}).get("sample_key") or ""),
                _json.dumps(members, ensure_ascii=False)[:100000],
                float(group.get("weight") or 0.0),
                _json.dumps(
                    sorted({int(m.get("source_id") or 0) for m in members if m}),
                    ensure_ascii=False,
                ),
                str(tenant_id),
            )
        )
    for start in range(0, len(rows), 200):
        conn.executemany(
            "INSERT INTO mining_dedup_map(profile_id, version_id, dedup_key,"
            " sample_key, members, weight, source_ids, tenant_id)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(profile_id, dedup_key) DO UPDATE SET"
            " sample_key=excluded.sample_key, members=excluded.members,"
            " weight=excluded.weight, source_ids=excluded.source_ids",
            rows[start : start + 200],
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
    min_page_support: int | None = None,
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
    from libref.services.code.usage_sources import (
        resolve_profile,
        source_limits_map,
        source_weight_map,
    )

    resolved_profile = resolve_profile(
        conn,
        version_id=version_id,
        name=profile,
        source_roles=source_roles,
        tenant_id=tenant_id,
    )
    profile_id = int(resolved_profile["id"])
    fingerprint = str(resolved_profile.get("fingerprint") or "")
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
    usage_family = (
        str(resolved_profile.get("name") or profile or "") != "implementation"
    )
    effective_page_support = (
        (int(min_page_support) if min_page_support is not None else 2)
        if usage_family
        else 0
    )
    if effective_page_support < 0:
        raise ValueError("min_page_support must be >= 0")
    rows, quality_dropped = filter_low_quality_rows(
        conn, version_id, list(rows), allow_partial=usage_family
    )
    weight_map = source_weight_map(conn, source_ids)
    limits_map = source_limits_map(conn, source_ids)
    capped, cap_report = apply_source_caps(rows, source_ids, limits_map)

    def _refresh_derived() -> dict:
        # One shared capped call set drives every derived rebuild; no repeated reads.
        nodes = refresh_feature_tree(
            conn, library_id, version_id, rows=capped, profile_id=profile_id
        )
        groups = refresh_clusters(
            conn,
            library_id,
            version_id,
            rows=capped,
            threshold=cluster_threshold,
            min_size=cluster_min_size,
            profile_id=profile_id,
        )
        facets = refresh_facets(
            conn, library_id, version_id, rows=capped, profile_id=profile_id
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

    def _report(dedup_groups: dict | None = None) -> dict:
        base = dict(cap_report)
        base["quality_dropped"] = int(quality_dropped)
        base["input_rows"] = len(rows)
        if dedup_groups is None:
            base.update({"samples": 0, "dedup_groups": 0, "dedup_collapsed": 0})
        else:
            members = sum(len(g.get("members") or []) for g in dedup_groups.values())
            base.update(
                {
                    "samples": int(members),
                    "dedup_groups": len(dedup_groups),
                    "dedup_collapsed": int(members - len(dedup_groups)),
                }
            )
        return base

    if not capped:
        _clear_derived(conn, version_id, profile_id)
        _write_run_stats(
            conn,
            version_id=version_id,
            profile_id=profile_id,
            fingerprint=fingerprint,
            truncated=_report(None),
            dedup={"groups": 0, "collapsed": 0},
            tenant_id=tenant_id,
        )
        conn.commit()
        return []
    scoped: dict[str, list[tuple]] = {}
    for row in capped:
        callee = str(row[0])
        if not callee:
            continue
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
        line = int(row[16]) if gap > 0 else int(row[5])
        scoped.setdefault(key, []).append(
            (
                line,
                int(row[7]),
                int(row[6]),
                int(row[4]),
                callee,
                shape,
                int(row[14] or 0),
                str(row[15] or ""),
                str(row[1] or ""),
                str(row[10] or ""),
            )
        )
    samples: list[dict[str, Any]] = []
    for key, items in scoped.items():
        ordered = sorted(items)
        names = [item[4] for item in ordered if item[4]]
        lines = [item[0] for item in ordered if item[4]]
        shapes = [(item[4], item[5]) for item in ordered if item[4]]
        if len(names) < 2:
            continue
        if len(names) > 1000:
            names, lines, shapes = names[:1000], lines[:1000], shapes[:1000]
        language = _language_for(str(ordered[0][8] or ""))
        shape_texts = [shape for _name, shape in shapes]
        member_sources = {int(item[6]) for item in ordered if item[6]}
        weight = max(
            [float(weight_map.get(sid, 1.0)) for sid in member_sources] or [1.0]
        )
        scope_member = {
            "sample_key": str(key),
            "caller_file": str(ordered[0][8]),
            "source_id": int(ordered[0][6]),
            "source_role": str(ordered[0][7]),
        }
        samples.append(
            {
                "dedup_key": dedup_key(language, names, shape_texts),
                "language": language,
                "names": names,
                "lines": lines,
                "shapes": shapes,
                "weight": weight,
                "representative": scope_member,
                "member": scope_member,
            }
        )
        # One scope contributes exactly one member; the representative doubles
        # as the scope identity used for evidence counts.
    if str(resolved_profile.get("name") or "") == "implementation":
        # Internal call sites stay independent evidence; exemplar folding only
        # applies to usage-family profiles.
        dedup_groups: dict[str, dict[str, Any]] = {}
        for index, sample in enumerate(samples):
            key = f"{sample['dedup_key']}\x00{index}"
            dedup_groups[key] = {
                "dedup_key": str(sample["dedup_key"]),
                "language": str(sample["language"]),
                "names": list(sample["names"]),
                "shapes": list(sample["shapes"]),
                "weight": float(sample["weight"]),
                "representative": dict(sample["representative"]),
                "members": [dict(sample["member"])],
            }
    else:
        dedup_groups = build_dedup_groups(samples)
    cleaned: list[tuple[list[str], list[int], list[tuple[str, str]]]] = []
    group_order: list[dict[str, Any]] = []
    if effective_page_support:
        # Mine over raw samples expanded by identical-code record twins:
        # ingestion stores a copied example once, but every record sharing
        # its code hash is a distinct page carrying the same sequence.
        # Dedup groups above still drive the dedup map and run report.
        hash_pages: dict[str, set[str]] = {}
        snippet_hash: dict[str, str] = {}
        for snippet_id, code_hash, record_url in conn.execute(
            "SELECT snippet_id, code_hash, url FROM doc_snippet_records"
            " WHERE version_id=?",
            (int(version_id),),
        ):
            if code_hash and record_url:
                hash_pages.setdefault(str(code_hash), set()).add(str(record_url))
            if code_hash:
                snippet_hash[str(snippet_id or "")] = str(code_hash)
        for sample in samples:
            member = dict(sample["member"])
            base_id = str(member.get("sample_key") or "").split("::", 1)[0]
            pages = set(hash_pages.get(snippet_hash.get(base_id, ""), set()))
            host = str(member.get("caller_file") or "")
            if host:
                pages.add(host)
            for page in sorted(pages or {host}):
                cleaned.append(
                    (
                        list(sample["names"]),
                        list(sample["lines"]),
                        list(sample["shapes"]),
                    )
                )
                page_member = dict(member)
                page_member["caller_file"] = page
                group_order.append(
                    {
                        "weight": float(sample["weight"]),
                        "members": [page_member],
                    }
                )
    else:
        for group in dedup_groups.values():
            names = list(group.get("names") or [])
            member = dict(group.get("representative") or {})
            scope_items = scoped.get(str(member.get("sample_key") or ""), [])
            ordered = sorted(scope_items)
            lines = [item[0] for item in ordered if item[4]][: len(names)]
            shapes = [(item[4], item[5]) for item in ordered if item[4]][: len(names)]
            cleaned.append((names, lines, shapes))
            group_order.append(group)
    str_seqs = [names for names, _lines, _shapes in cleaned]
    positions = [lines for _names, lines, _shapes in cleaned]
    shape_counts = tied_shape_counts(
        [pair for _names, _lines, shapes in cleaned for pair in shapes]
    )

    def _empty() -> list[dict]:
        _clear_derived(conn, version_id, profile_id)
        _refresh_derived()
        _write_dedup_map(
            conn,
            version_id=version_id,
            profile_id=profile_id,
            groups={},
            tenant_id=tenant_id,
        )
        _write_run_stats(
            conn,
            version_id=version_id,
            profile_id=profile_id,
            fingerprint=fingerprint,
            truncated=_report(dedup_groups),
            dedup={"groups": 0, "collapsed": 0},
            tenant_id=tenant_id,
        )
        conn.commit()
        _refresh_doc_derived(conn, library, version, profile, tenant_id, ecosystem)
        return []

    if not str_seqs:
        return _empty()
    if topn is not None:
        ranked = _freq.exact_counts([n for seq in str_seqs for n in seq])
        allowed = _freq.top_exact_names(ranked, topn)
        filtered: list[tuple[tuple, dict]] = []
        for (names, lines, shapes), group in zip(cleaned, group_order):
            keep = [n for n in names if n in allowed]
            if not keep:
                continue
            keep_lines = [line for name, line in zip(names, lines) if name in allowed]
            keep_shapes = [(n, s) for n, s in shapes if n in allowed]
            filtered.append(((keep, keep_lines, keep_shapes), group))
        cleaned = [entry for entry, _group in filtered]
        group_order = [group for _entry, group in filtered]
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
    # Page-support mode mines candidates at the minimum support, then
    # re-scores each pattern by the distinct host pages carrying it, so
    # copied canonical examples count by reach rather than by fold count.
    candidate_minsup = 2 if effective_page_support else minsup
    mined = miner.frequent(candidate_minsup, closed=True)
    group_pages: list[set[str]] = [
        {
            str(member.get("caller_file") or "")
            for member in (group.get("members") or [])
            if str(member.get("caller_file") or "")
        }
        for group in group_order
    ]
    if effective_page_support:
        # A corpus spanning fewer pages than the threshold can never reach
        # it; cap the bar at the pages actually present.
        total_pages = len(set().union(*group_pages)) if group_pages else 0
        if total_pages:
            effective_page_support = min(effective_page_support, total_pages)

    def _page_support(pattern_names: list[str]) -> int:
        pages: set[str] = set()
        for seq, seq_pages in zip(str_seqs, group_pages):
            pos = 0
            for name in pattern_names:
                while pos < len(seq) and seq[pos] != name:
                    pos += 1
                if pos >= len(seq):
                    break
                pos += 1
            else:
                pages |= seq_pages
        return len(pages)

    group_weights = [float(group.get("weight") or 0.0) for group in group_order]
    results: list[dict] = []
    wanted: list[str] = []
    batch: list[tuple] = []
    for support, pattern in mined or []:
        names = _norm.decode_pattern(list(pattern), reverse)
        stored_support = int(support)
        if effective_page_support:
            if len(set(names)) < 2:
                continue
            page_support = _page_support(names)
            if page_support < effective_page_support:
                continue
            stored_support = page_support
        encoded = [table[name] for name in names if name in table]
        weighted = 0.0
        for seq_id, _pos in miner._matches_of(encoded):
            if 0 <= seq_id < len(group_weights):
                weighted += group_weights[seq_id]
        payload = _json.dumps(names, ensure_ascii=False)
        phash = _pattern_hash(names)
        wanted.append(phash)
        batch.append(
            (
                library_id,
                version_id,
                profile_id,
                payload,
                phash,
                int(stored_support),
                float(weighted),
            )
        )
        results.append(
            {
                "pattern": names,
                "support": int(stored_support),
                "weighted_support": float(weighted),
                "is_closed": 1,
                "shape_audit": {name: shape_counts.get(name, {}) for name in names},
            }
        )
    if batch:
        conn.executemany(
            "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
            " pattern_hash, support, weighted_support, is_closed)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, 1)"
            " ON CONFLICT(profile_id, pattern_hash) DO UPDATE SET"
            " pattern=excluded.pattern, support=excluded.support,"
            " weighted_support=excluded.weighted_support, is_closed=1",
            batch,
        )
    _delete_not_in(conn, "seq_patterns", version_id, profile_id, "pattern_hash", wanted)
    _delete_not_in(
        conn, "pattern_labels", version_id, profile_id, "pattern_hash", wanted
    )
    _write_dedup_map(
        conn,
        version_id=version_id,
        profile_id=profile_id,
        groups=dedup_groups,
        tenant_id=tenant_id,
    )
    _write_run_stats(
        conn,
        version_id=version_id,
        profile_id=profile_id,
        fingerprint=fingerprint,
        truncated=_report(dedup_groups),
        dedup={
            "groups": len(dedup_groups),
            "collapsed": sum(len(g.get("members") or []) for g in dedup_groups.values())
            - len(dedup_groups),
        },
        tenant_id=tenant_id,
    )
    _refresh_derived()
    conn.commit()
    _refresh_doc_derived(conn, library, version, profile, tenant_id, ecosystem)
    results.sort(
        key=lambda r: (
            -float(r.get("weighted_support", 0.0)),
            -r["support"],
            r["pattern"],
        )
    )
    return results
