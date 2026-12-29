"""Human-audit debug collection for the retrieval chain.

Inert unless explicitly enabled: a disabled collector records nothing and
attaches nothing, so the hot path pays one attribute check. Exits decide at
construction time whether to pass a collector; the MCP exit never does.
"""

from __future__ import annotations

from typing import Any

__all__ = ["DebugCollector", "build_debug_collector"]

# Stages recorded for a search and answer; the order is the pipeline order.
STAGES = (
    "fts",
    "vec",
    "expansion",
    "fused",
    "filter",
    "rerank",
    "final",
    "materials",
)


class DebugCollector:
    """Accumulate per-stage score snapshots and attach them to a response."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = bool(enabled)
        self._stages: dict[str, list[dict[str, Any]]] = {}

    @staticmethod
    def _score_value(value: Any) -> Any:
        if isinstance(value, (int, float)):
            return float(value)
        return value

    def record(
        self,
        stage: str,
        ids: list[int],
        scores: dict[int, Any] | None = None,
    ) -> None:
        """Record one pipeline stage as an ordered (doc_id, score) list."""
        if not self.enabled:
            return
        self._stages[stage] = [
            {
                "id": int(doc_id),
                "score": self._score_value(scores[doc_id])
                if scores and doc_id in scores
                else None,
            }
            for doc_id in ids
        ]

    def attach(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Attach the collected snapshot under a dedicated namespace; never touch existing keys."""
        if not self.enabled or not self._stages:
            return payload
        payload["debug"] = self.snapshot()
        return payload

    def snapshot(self) -> dict[str, Any]:
        return {"stages": {s: self._stages[s] for s in STAGES if s in self._stages}}


def build_debug_collector(settings: Any) -> DebugCollector:
    """Resolve the debug flag from settings; a disabled collector is inert."""
    from libref.config import setting_or_default

    return DebugCollector(bool(setting_or_default(settings, "retrieval_debug")))
