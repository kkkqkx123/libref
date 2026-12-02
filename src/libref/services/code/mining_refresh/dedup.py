"""Cross-source sample dedup: normalized key over language plus call shape."""

from __future__ import annotations

from typing import Any

ROLE_PRIORITY = {
    "official_example": 0,
    "doc_snippet": 1,
    "readme": 2,
    "test": 3,
    "reference_project": 4,
    "implementation": 5,
}


def normalize_shape(shape: Any) -> str:
    """Collapse whitespace in a call-shape signature for stable identity."""
    return " ".join(str(shape or "").split())


def dedup_key(language: str, names: list[str], shapes: list[str]) -> str:
    """Identity of one usage sample across corpus sources."""
    lang = str(language or "unknown").strip().lower() or "unknown"
    body = "\0".join(
        f"{name}\0{normalize_shape(shape)}" for name, shape in zip(names, shapes)
    )
    return f"{lang}\0{body}"


def role_priority(role: str) -> int:
    """Official sources win representative elections; unknown roles sink."""
    return int(ROLE_PRIORITY.get(str(role or ""), 9))


def build_dedup_groups(samples: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Fold samples sharing one key, keeping the official-first representative."""
    groups: dict[str, dict[str, Any]] = {}
    for sample in samples:
        key = str(sample.get("dedup_key") or "")
        if not key:
            continue
        slot = groups.get(key)
        if slot is None:
            groups[key] = {
                "dedup_key": key,
                "language": str(sample.get("language") or "unknown"),
                "names": list(sample.get("names") or []),
                "shapes": list(sample.get("shapes") or []),
                "weight": float(sample.get("weight") or 0.0),
                "representative": dict(sample.get("representative") or {}),
                "members": [dict(sample.get("member") or {})],
            }
            continue
        weight = float(sample.get("weight") or 0.0)
        if weight > float(slot["weight"]):
            slot["weight"] = weight
        candidate = dict(sample.get("representative") or {})
        current = dict(slot["representative"] or {})
        if _preferred(candidate, current):
            slot["representative"] = candidate
            slot["language"] = str(sample.get("language") or slot["language"])
            slot["names"] = list(sample.get("names") or slot["names"])
            slot["shapes"] = list(sample.get("shapes") or slot["shapes"])
        slot["members"].append(dict(sample.get("member") or {}))
    return groups


def _preferred(candidate: dict[str, Any], current: dict[str, Any]) -> bool:
    """Official role wins; ties break on file order then sample identity."""
    if not current:
        return True
    if role_priority(str(candidate.get("source_role") or "")) != role_priority(
        str(current.get("source_role") or "")
    ):
        return role_priority(str(candidate.get("source_role") or "")) < role_priority(
            str(current.get("source_role") or "")
        )
    if str(candidate.get("caller_file") or "") != str(current.get("caller_file") or ""):
        return str(candidate.get("caller_file") or "") < str(
            current.get("caller_file") or ""
        )
    return str(candidate.get("sample_key") or "") < str(current.get("sample_key") or "")
