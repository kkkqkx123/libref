"""Usage corpus sources and reproducible mining profiles."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from libref.astminer.models import TARGET_STATUS_UNCONFIRMED

SOURCE_ROLES = frozenset(
    {
        "official_example",
        "doc_snippet",
        "readme",
        "test",
        "reference_project",
        "implementation",
    }
)
USAGE_ROLES = SOURCE_ROLES - {"implementation"}
ORIGIN_KINDS = frozenset(
    {
        "repo_file",
        "html_code_block",
        "markdown_fence",
        "rustdoc_doctest",
        "manual_snippet",
    }
)
ROLE_DEFAULT_WEIGHT = {
    "official_example": 1.0,
    "doc_snippet": 1.0,
    "readme": 0.8,
    "test": 0.6,
    "reference_project": 0.4,
    "implementation": 1.0,
}
ROLE_DEFAULT_LIMITS = {
    "official_example": {
        "max_per_file": 200,
        "max_per_source": 5000,
        "max_per_project": 20000,
    },
    "doc_snippet": {
        "max_per_file": 200,
        "max_per_source": 5000,
        "max_per_project": 20000,
    },
    "readme": {
        "max_per_file": 100,
        "max_per_source": 2000,
        "max_per_project": 10000,
    },
    "test": {
        "max_per_file": 50,
        "max_per_source": 500,
        "max_per_project": 2000,
    },
    "reference_project": {
        "max_per_file": 50,
        "max_per_source": 500,
        "max_per_project": 2000,
    },
    "implementation": {
        "max_per_file": 500,
        "max_per_source": 20000,
        "max_per_project": 100000,
    },
}
_LIMIT_KEYS = ("max_per_file", "max_per_source", "max_per_project")


def normalize_weight(role: str, weight: Any = None) -> float:
    """Clamp an explicit weight, falling back to the role default."""
    import math

    if weight is None:
        return float(ROLE_DEFAULT_WEIGHT.get(str(role), 1.0))
    try:
        value = float(weight)
    except TypeError, ValueError:
        return float(ROLE_DEFAULT_WEIGHT.get(str(role), 1.0))
    if not math.isfinite(value):
        return float(ROLE_DEFAULT_WEIGHT.get(str(role), 1.0))
    return max(0.0, min(10.0, value))


def normalize_limits(role: str, limits: Any = None) -> dict[str, int]:
    """Merge role defaults with explicit per-layer caps."""
    merged = dict(ROLE_DEFAULT_LIMITS.get(str(role), {}))
    if isinstance(limits, dict):
        for key in _LIMIT_KEYS:
            raw = limits.get(key)
            if raw is None:
                continue
            try:
                value = int(raw)
            except TypeError, ValueError:
                continue
            if isinstance(raw, bool) or value < 1:
                continue
            merged[key] = value
    return merged


def source_weight_map(conn, source_ids: list[int]) -> dict[int, float]:
    """Registered weight per source, defaulting unknown ids to one."""
    ids = sorted({int(v) for v in source_ids})
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    try:
        rows = conn.execute(
            f"SELECT id, source_role, weight FROM code_sources WHERE id IN ({marks})",
            ids,
        ).fetchall()
    except Exception:  # noqa: BLE001 -- partial schemas read as unweighted
        return {int(v): 1.0 for v in ids}
    out: dict[int, float] = {}
    for sid, role, weight in rows:
        try:
            out[int(sid)] = normalize_weight(str(role), weight)
        except Exception:  # noqa: BLE001 -- invalid stored weight falls back
            out[int(sid)] = 1.0
    for sid in ids:
        out.setdefault(int(sid), 1.0)
    return out


def source_limits_map(conn, source_ids: list[int]) -> dict[int, dict[str, int]]:
    """Effective per-source caps with role defaults applied."""
    ids = sorted({int(v) for v in source_ids})
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    try:
        rows = conn.execute(
            f"SELECT id, source_role, limits FROM code_sources WHERE id IN ({marks})",
            ids,
        ).fetchall()
    except Exception:  # noqa: BLE001 -- partial schemas read as unlimited
        return {int(v): {} for v in ids}
    out: dict[int, dict[str, int]] = {}
    for sid, role, raw in rows:
        out[int(sid)] = normalize_limits(str(role), _load(raw, {}))
    for sid in ids:
        out.setdefault(int(sid), {})
    return out


DEFAULT_PROFILE = "usage"
MACRO_POLICY_EXCLUDE = "exclude"
MACRO_POLICY_REVIEW_ONLY = "review_only"
MACRO_POLICY_APPROVED_ONLY = "approved_only"
MACRO_POLICIES = frozenset(
    {MACRO_POLICY_EXCLUDE, MACRO_POLICY_REVIEW_ONLY, MACRO_POLICY_APPROVED_ONLY}
)


def normalize_macro_policy(policy: Any = None, name: str | None = None) -> str:
    """Resolve the macro policy attached to one mining profile."""
    if policy is None:
        if name in (None, DEFAULT_PROFILE, "implementation", "all"):
            return MACRO_POLICY_EXCLUDE
        return MACRO_POLICY_REVIEW_ONLY
    value = str(policy).strip()
    if value not in MACRO_POLICIES:
        raise ValueError(f"unsupported macro policy: {value}")
    return value


def _normalize_version(value: Any) -> str:
    """Normalize tag and dependency spellings for an exact version check."""
    return str(value or "").strip().removeprefix("v")


def source_target_status(
    role: str,
    declared_version: Any,
    target_version: Any,
    *,
    version_required: bool = False,
) -> str:
    """Decide whether a source's declared dependency pins the target version.

    Only sources that explicitly opt into a version policy are checked. An
    absent or mismatched declaration is never treated as compatible.
    """
    if role == "implementation":
        return ""
    if not version_required and not declared_version:
        return ""
    declared = _normalize_version(declared_version)
    if declared and declared == _normalize_version(target_version):
        return ""
    return TARGET_STATUS_UNCONFIRMED


def _dump(value: Any) -> str:
    """Stable JSON text for identity and audit fields."""
    if value is None:
        return "{}"
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _load(raw: Any, default: Any) -> Any:
    if not raw:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except ValueError:
        return default


def register_source(
    conn,
    *,
    version_id: int,
    source_key: str,
    source_role: str,
    origin_kind: str = "repo_file",
    source_url: str = "",
    commit_sha: str = "",
    selection: Any = None,
    target_filter: Any = None,
    weight: Any = None,
    limits: Any = None,
    enabled: bool = True,
    tenant_id: str = "default",
) -> int:
    """Register or refresh one usage corpus source for a target version."""
    if source_role not in SOURCE_ROLES:
        raise ValueError(f"unsupported source role: {source_role}")
    if origin_kind not in ORIGIN_KINDS:
        raise ValueError(f"unsupported origin kind: {origin_kind}")
    if not str(source_key).strip():
        raise ValueError("source_key must not be empty")
    norm_weight = normalize_weight(source_role, weight)
    norm_limits = normalize_limits(source_role, limits)
    row = conn.execute(
        "SELECT id FROM code_sources WHERE version_id=? AND source_key=?",
        (int(version_id), str(source_key)),
    ).fetchone()
    values = (
        int(version_id),
        str(source_key),
        str(source_role),
        str(origin_kind),
        str(source_url or ""),
        str(commit_sha or ""),
        _dump(selection),
        _dump(target_filter),
        float(norm_weight),
        _dump(norm_limits),
        1 if enabled else 0,
        str(tenant_id),
    )
    if row is None:
        cur = conn.execute(
            "INSERT INTO code_sources(version_id, source_key, source_role, origin_kind,"
            " source_url, commit_sha, selection, target_filter, weight, limits, enabled, tenant_id)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            values,
        )
        return int(cur.lastrowid)
    conn.execute(
        "UPDATE code_sources SET source_role=?, origin_kind=?, source_url=?, commit_sha=?,"
        " selection=?, target_filter=?, weight=?, limits=?, enabled=?, tenant_id=?"
        " WHERE id=?",
        values[2:] + (int(row[0]),),
    )
    return int(row[0])


def list_sources(
    conn,
    version_id: int,
    *,
    enabled_only: bool = False,
    tenant_id: str | None = None,
) -> list[dict[str, Any]]:
    """Read registered sources for one version."""
    sql = "SELECT * FROM code_sources WHERE version_id=?"
    params: list[Any] = [int(version_id)]
    if enabled_only:
        sql += " AND enabled=1"
    if tenant_id not in (None, "*"):
        sql += " AND tenant_id=?"
        params.append(str(tenant_id))
    sql += " ORDER BY id"
    return [_source_dict(row) for row in conn.execute(sql, params).fetchall()]


def _source_dict(row) -> dict[str, Any]:
    keys = (
        "id",
        "version_id",
        "source_key",
        "source_role",
        "origin_kind",
        "source_url",
        "commit_sha",
        "selection",
        "target_filter",
        "weight",
        "limits",
        "enabled",
        "tenant_id",
    )
    item = {key: row[idx] for idx, key in enumerate(keys)}
    item["selection"] = _load(item["selection"], {})
    item["target_filter"] = _load(item["target_filter"], {})
    item["limits"] = _load(item["limits"], {})
    item["enabled"] = bool(item["enabled"])
    return item


def update_source_commit(conn, source_id: int, commit_sha: str) -> None:
    """Fill in the commit after a clone establishes the pinned source identity."""
    conn.execute(
        "UPDATE code_sources SET commit_sha=? WHERE id=?",
        (str(commit_sha or ""), int(source_id)),
    )


def update_source_url(conn, source_id: int, source_url: str) -> None:
    """Replace a local checkout path with the canonical repository address."""
    conn.execute(
        "UPDATE code_sources SET source_url=? WHERE id=?",
        (str(source_url or ""), int(source_id)),
    )


def profile_source_context(conn, source_ids: list[int] | set[int]) -> dict[str, Any]:
    """Describe profile sources for provenance hints and review gates."""
    ids = sorted({int(value) for value in source_ids})
    if not ids:
        return {"roles": [], "keys": [], "commits": [], "urls": [], "hint": ""}
    marks = ",".join("?" for _ in ids)
    try:
        rows = conn.execute(
            "SELECT source_key, source_role, source_url, commit_sha, target_filter,"
            " weight FROM code_sources WHERE id IN "
            f"({marks}) ORDER BY id",
            ids,
        ).fetchall()
    except Exception:  # noqa: BLE001 -- read models may run on partial test schemas
        return {"roles": [], "keys": [], "commits": [], "urls": [], "hint": ""}
    roles = sorted({str(row[1]) for row in rows})
    keys = [str(row[0]) for row in rows]
    commits = sorted({str(row[3]) for row in rows if row[3]})
    urls = sorted({str(row[2]) for row in rows if row[2]})
    filters = [_load(row[4], {}) for row in rows]
    versions = sorted(
        {str(item.get("declared_library_version") or "") for item in filters} - {""}
    )
    repositories = sorted(
        {str(item.get("repository") or "") for item in filters} - {""}
    )
    tags = sorted({str(item.get("target_tag") or "") for item in filters} - {""})
    parts = [", ".join(roles) or "unknown role"]
    if repositories:
        parts.append("repositories: " + ", ".join(repositories))
    if tags:
        parts.append("tags: " + ", ".join(tags))
    urls_text = ", ".join(
        f"{url}@{commit}" if commit else url for url, commit in zip(urls, commits)
    )
    if urls_text:
        parts.append(urls_text)
    if versions:
        parts.append("declared target " + ", ".join(versions))
    weights: dict[str, float] = {}
    for row in rows:
        try:
            weights[str(row[0])] = normalize_weight(str(row[1]), row[5])
        except Exception:  # noqa: BLE001 -- invalid stored weight falls back
            weights[str(row[0])] = 1.0
    weight_text = ", ".join(f"{key}={weights[key]:g}" for key in keys if key in weights)
    if weight_text:
        parts.append("weights: " + weight_text)
    hint = "review sample; " + "; ".join(parts)
    if "reference_project" in roles:
        hint += "; unofficial source, not an official recommendation"
    return {
        "roles": roles,
        "keys": keys,
        "commits": commits,
        "urls": urls,
        "weights": weights,
        "hint": hint,
    }


def _source_identities(conn, source_ids: list[int]) -> list[str]:
    """Stable identity text for every source participating in a profile."""
    ids = sorted({int(v) for v in source_ids})
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT id, source_key, source_role, origin_kind, source_url, commit_sha,"
        " selection, target_filter, weight, limits, enabled, tenant_id"
        f" FROM code_sources WHERE id IN ({marks})",
        ids,
    ).fetchall()
    identities: list[str] = []
    for row in rows:
        identities.append(
            _dump(
                (
                    int(row[0]),
                    str(row[1]),
                    str(row[2]),
                    str(row[3]),
                    str(row[4]),
                    str(row[5]),
                    _load(row[6], {}),
                    _load(row[7], {}),
                    float(row[8]),
                    _load(row[9], {}),
                    bool(row[10]),
                    str(row[11]),
                )
            )
        )
    return sorted(identities)


def _macro_fact_identities(conn, source_ids: list[int]) -> list[str]:
    """Target macro definition identities that make a profile result reproducible."""
    ids = sorted({int(value) for value in source_ids})
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    versions = sorted(
        {
            int(row[0])
            for row in conn.execute(
                f"SELECT DISTINCT version_id FROM code_sources WHERE id IN ({marks})",
                ids,
            ).fetchall()
        }
    )
    if not versions:
        return []
    marks = ",".join("?" for _ in versions)
    rows = conn.execute(
        "SELECT qualified_name, macro_body_hash, macro_body_signature FROM api_entities"
        f" WHERE version_id IN ({marks}) AND kind='macro' ORDER BY qualified_name",
        versions,
    ).fetchall()
    return [_dump((str(row[0]), str(row[1] or ""), str(row[2] or ""))) for row in rows]


def _fingerprint(conn, source_ids: list[int], support_mode: str, params: Any) -> str:
    blob = _dump(
        {
            "sources": _source_identities(conn, source_ids),
            "macros": _macro_fact_identities(conn, source_ids),
            "support": support_mode,
            "params": params or {},
        }
    ).encode()
    return hashlib.sha1(blob).hexdigest()


def profile_fingerprint(
    conn,
    source_ids: list[int],
    support_mode: str = "sample",
    params: Any = None,
) -> str:
    """Recompute a profile fingerprint from its current source rules."""
    return _fingerprint(
        conn, sorted({int(v) for v in source_ids}), support_mode, params
    )


def ensure_profile(
    conn,
    *,
    version_id: int,
    name: str,
    source_ids: list[int],
    support_mode: str = "sample",
    params: Any = None,
    tenant_id: str = "default",
) -> int:
    """Create or refresh one mining profile and return its identity."""
    if not str(name).strip():
        raise ValueError("profile name must not be empty")
    ids = sorted({int(v) for v in source_ids})
    fingerprint = _fingerprint(conn, ids, support_mode, params)
    row = conn.execute(
        "SELECT id, fingerprint FROM mining_profiles WHERE version_id=? AND name=?",
        (int(version_id), str(name)),
    ).fetchone()
    values = (
        _dump(ids),
        str(support_mode),
        _dump(params),
        fingerprint,
        str(tenant_id),
    )
    if row is None:
        cur = conn.execute(
            "INSERT INTO mining_profiles(version_id, name, source_ids, support_mode,"
            " params, fingerprint, tenant_id) VALUES(?,?,?,?,?,?,?)",
            (int(version_id), str(name), *values),
        )
        return int(cur.lastrowid)
    conn.execute(
        "UPDATE mining_profiles SET source_ids=?, support_mode=?, params=?,"
        " fingerprint=?, tenant_id=? WHERE id=?",
        (*values, int(row[0])),
    )
    return int(row[0])


def _usage_source_ids(conn, version_id: int, tenant_id: str) -> list[int]:
    sql = (
        "SELECT id FROM code_sources WHERE version_id=? AND enabled=1"
        " AND source_role!='implementation'"
    )
    params: list[Any] = [int(version_id)]
    if tenant_id not in (None, "*"):
        sql += " AND tenant_id=?"
        params.append(str(tenant_id))
    sql += " ORDER BY id"
    return [int(r[0]) for r in conn.execute(sql, params).fetchall()]


def resolve_profile(
    conn,
    *,
    version_id: int,
    name: str | None = None,
    source_ids: list[int] | None = None,
    source_roles: list[str] | tuple[str, ...] | None = None,
    support_mode: str = "sample",
    macro_policy: Any = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Resolve a mining profile without rewriting the default usage profile."""
    overrides = source_ids is not None or source_roles is not None
    wanted_roles: list[str] = []
    if source_roles is not None:
        wanted_roles = sorted({str(r).strip() for r in source_roles if str(r).strip()})
        unknown = [role for role in wanted_roles if role not in SOURCE_ROLES]
        if unknown:
            raise ValueError(f"unsupported source role: {unknown[0]}")
    policy = normalize_macro_policy(macro_policy, name)
    params: dict[str, Any] = {"macro_policy": policy}
    if wanted_roles:
        params["source_roles"] = wanted_roles

    if source_ids is not None:
        ids = sorted({int(v) for v in source_ids})
    elif name in ("implementation", "all"):
        sql = (
            "SELECT id, source_role FROM code_sources WHERE version_id=? AND enabled=1"
        )
        query_params: list[Any] = [int(version_id)]
        if tenant_id not in (None, "*"):
            sql += " AND tenant_id=?"
            query_params.append(str(tenant_id))
        rows = conn.execute(sql, query_params).fetchall()
        if name == "implementation":
            ids = sorted(int(r[0]) for r in rows if str(r[1]) == "implementation")
        else:
            ids = sorted(int(r[0]) for r in rows)
        pid = ensure_profile(
            conn,
            version_id=int(version_id),
            name=str(name),
            source_ids=ids,
            support_mode=support_mode,
            params=params,
            tenant_id=tenant_id,
        )
        return {
            "id": pid,
            "name": str(name),
            "source_ids": ids,
            "support_mode": support_mode,
            "macro_policy": policy,
            "fingerprint": profile_fingerprint(conn, ids, support_mode, params),
        }
    else:
        ids = _usage_source_ids(conn, version_id, tenant_id)
        if wanted_roles:
            marks = ",".join("?" for _ in wanted_roles)
            sql = (
                "SELECT id FROM code_sources WHERE version_id=? AND enabled=1"
                f" AND source_role IN ({marks})"
            )
            query_params = [int(version_id), *wanted_roles]
            if tenant_id not in (None, "*"):
                sql += " AND tenant_id=?"
                query_params.append(str(tenant_id))
            sql += " ORDER BY id"
            rows = conn.execute(sql, query_params).fetchall()
            ids = sorted({int(r[0]) for r in rows})

    profile_name = name or DEFAULT_PROFILE
    changed = False
    fingerprint = ""
    if name is not None and name not in (DEFAULT_PROFILE, "implementation", "all"):
        row = conn.execute(
            "SELECT id, source_ids, support_mode, params, fingerprint"
            " FROM mining_profiles WHERE version_id=? AND name=?",
            (int(version_id), str(name)),
        ).fetchone()
        if row is not None:
            stored_params = _load(row[3], {})
            if macro_policy is None and isinstance(stored_params, dict):
                policy = normalize_macro_policy(stored_params.get("macro_policy"), name)
                params["macro_policy"] = policy
            stored_ids = sorted(int(v) for v in _load(row[1], []) if str(v).strip())
            if not overrides or (stored_ids == ids and str(row[2]) == support_mode):
                fingerprint = profile_fingerprint(conn, stored_ids, str(row[2]), params)
                changed = fingerprint != str(row[4] or "")
                if changed:
                    conn.execute(
                        "UPDATE mining_profiles SET params=?, fingerprint=? WHERE id=?",
                        (_dump(params), fingerprint, int(row[0])),
                    )
                return {
                    "id": int(row[0]),
                    "name": str(name),
                    "source_ids": stored_ids,
                    "support_mode": str(row[2]),
                    "macro_policy": policy,
                    "fingerprint": fingerprint,
                    "fingerprint_changed": changed,
                }
            suffix = _fingerprint(conn, ids, support_mode, params)[:12]
            profile_name = f"{name}:{suffix}"
    elif overrides:
        suffix = _fingerprint(conn, ids, support_mode, params)[:12]
        profile_name = f"{DEFAULT_PROFILE}:{suffix}"

    pid = ensure_profile(
        conn,
        version_id=int(version_id),
        name=profile_name,
        source_ids=ids,
        support_mode=support_mode,
        params=params,
        tenant_id=tenant_id,
    )
    fingerprint = profile_fingerprint(conn, ids, support_mode, params)
    return {
        "id": pid,
        "name": profile_name,
        "source_ids": ids,
        "support_mode": support_mode,
        "macro_policy": policy,
        "fingerprint": fingerprint,
        "fingerprint_changed": changed,
    }


def macro_body_diff(
    conn, source_version_id: int, target_version_id: int
) -> dict[str, Any]:
    """Compare recorded macro body identities between two library versions."""

    def load(version_id: int) -> dict[str, str]:
        rows = conn.execute(
            "SELECT qualified_name, macro_body_hash FROM api_entities"
            " WHERE version_id=? AND kind='macro' ORDER BY qualified_name",
            (int(version_id),),
        ).fetchall()
        return {str(row[0]): str(row[1] or "") for row in rows}

    source = load(source_version_id)
    target = load(target_version_id)
    changed = sorted(
        name for name in source.keys() & target.keys() if source[name] != target[name]
    )
    return {
        "source_macros": len(source),
        "target_macros": len(target),
        "changed": changed,
        "added": sorted(target.keys() - source.keys()),
        "removed": sorted(source.keys() - target.keys()),
    }
