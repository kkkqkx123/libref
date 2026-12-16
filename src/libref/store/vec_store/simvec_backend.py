"""Local simvec engine binding and store implementation."""

from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from libref.store.vec_store.helpers import (
    _WRITE_BATCH,
    VectorStore,
    _doc_id_from_simvec,
    _normalize_tenant_id,
    _simvec_id,
    _split_point,
    _tenant_scoped,
)
from libref.store.vec_store.meta import (
    MetaWriter,
    _check_capacity,
    _read_profile,
    _write_vec_meta,
)
from libref.store.vec_store.profile import VectorProfile, _needs_recreate


class SimvecLoadError(Exception):
    """Native simvec library or binding unavailable; the message names which half is missing."""


def _simvec_bindings_dir() -> Path:
    """Wrapper package location in a source checkout, used only when nothing is installed.

    The relative depth of ``libref`` differs between layouts (``src/libref`` in
    a checkout, ``site-packages/libref`` in a wheel), so the directory is found
    by looking for the wrapper itself rather than by counting parents. When the
    wrapper is installed there is nothing to find here, which is what the
    caller's first import attempt covers.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "crates" / "simvec" / "bindings" / "python"
        if (candidate / "simvec" / "__init__.py").exists():
            return candidate
    return here.parents[3] / "crates" / "simvec" / "bindings" / "python"


_BOUND_LIB: str | None = None


def _forget_simvec_modules() -> None:
    """Drop cached wrapper modules so a different native library can be bound."""
    for name in [
        n for n in list(sys.modules) if n == "simvec" or n.startswith("simvec.")
    ]:
        sys.modules.pop(name, None)


def _simvec_load_failure(
    exc: BaseException | None, *, lib_hint: str | None, source: Path, packaged: bool
) -> str:
    """Name the missing half: the Python wrapper or the native library.

    The two failures used to share one message, which pointed every caller at
    the crate build even when the crate was fine and only the wrapper package
    was absent from the image.
    """
    missing_package = isinstance(exc, ModuleNotFoundError) and (
        (exc.name or "").split(".")[0] == "simvec"
    )
    if missing_package or not packaged:
        where = f"at {source}" if packaged else f"at {source} (absent)"
        return (
            "the simvec Python wrapper is not importable: no 'simvec' package on "
            f"sys.path and none {where}. Install the wrapper into site-packages "
            "(the runtime image copies crates/simvec/bindings/python/simvec) or "
            "run from a source checkout that has crates/simvec"
        )
    detail = f"{type(exc).__name__}: {exc}" if exc is not None else "unknown error"
    target = f"from {lib_hint}" if lib_hint else "(simvec_lib is unset)"
    return (
        f"the simvec Python wrapper imported but the native library failed to load "
        f"{target}: {detail}. Build it with cargo build --release --features c_api "
        "--manifest-path crates/simvec/Cargo.toml and point the simvec_lib setting at "
        "the resulting libsimvec"
    )


def _load_simvec_module(importlib, lib_hint: str | None = None):
    """Import the wrapper: an installed package first, then the source tree.

    Installed wins because the runtime image ships the wrapper into
    site-packages and has no ``crates/`` directory at all; the source tree is
    the fallback for a checkout that was never installed.
    """
    first: BaseException | None = None
    try:
        return importlib.import_module("simvec")
    except Exception as exc:  # noqa: BLE001 — the source-tree layout is tried next
        first = exc
    source = _simvec_bindings_dir()
    packaged = (source / "simvec" / "__init__.py").exists()
    if packaged:
        inserted = str(source) not in sys.path
        if inserted:
            sys.path.insert(0, str(source))
        try:
            return importlib.import_module("simvec")
        except Exception as exc:  # noqa: BLE001 — reported by the caller
            first = exc
        finally:
            if inserted:
                with contextlib.suppress(ValueError):
                    sys.path.remove(str(source))
    raise SimvecLoadError(
        _simvec_load_failure(
            first,
            lib_hint=lib_hint,
            source=source,
            packaged=packaged,
        )
    ) from first


def _import_simvec_binding(lib: str | os.PathLike[str] | None = None):
    """Import the ctypes binding scoped to this loader; explicit path beats environment beats default discovery."""
    import importlib

    global _BOUND_LIB
    wanted = None if lib is None else os.path.abspath(os.fspath(lib))
    if wanted is not None:
        os.environ["SIMVEC_LIB"] = wanted
        # The module resolves its ctypes function table at import time, so a
        # different library needs a fresh module rather than the cached one.
        if _BOUND_LIB is not None and wanted != _BOUND_LIB:
            _forget_simvec_modules()
    # The installed wrapper resolves the native library at import time from
    # the SIMVEC_LIB environment bridge; an explicit configured path is the
    # only value this backend writes there.
    try:
        module = _load_simvec_module(importlib, lib_hint=wanted)
    except SimvecLoadError:
        _forget_simvec_modules()
        raise
    _BOUND_LIB = wanted
    return module


_ENGINES: dict[str, Any] = {}


_ENGINES_LOCK = threading.Lock()


def simvec_available(lib: str | os.PathLike[str] | None = None) -> bool:
    """Whether the native simvec binding imports; used for test skip decisions."""
    try:
        _import_simvec_binding(lib)
    except SimvecLoadError:
        return False
    return True


def _open_simvec_engine(root: Path, lib: str | os.PathLike[str] | None = None):
    key = os.path.abspath(os.fspath(root))
    with _ENGINES_LOCK:
        engine = _ENGINES.get(key)
        if engine is None:
            os.makedirs(key, exist_ok=True)
            engine = _import_simvec_binding(lib).Engine(key)
            _ENGINES[key] = engine
        return engine


def close_simvec_engines() -> None:
    """Release cached engines; used by tests and process teardown."""
    while True:
        with _ENGINES_LOCK:
            item = _ENGINES.popitem() if _ENGINES else None
        if item is None:
            return
        with contextlib.suppress(Exception):
            item[1].close()


def simvec_root_for(db_path, simvec_dir=None) -> Path:
    """Derive the engine root from the database file; explicit directory wins, memory databases share one cached root."""
    global _MEM_SIMVEC_ROOT
    if simvec_dir is not None:
        return Path(os.fspath(simvec_dir))
    raw = os.fspath(db_path)
    if raw == ":memory:":
        with _ENGINES_LOCK:
            if _MEM_SIMVEC_ROOT is None:
                _MEM_SIMVEC_ROOT = Path(tempfile.mkdtemp(prefix="libref-simvec-"))
            return _MEM_SIMVEC_ROOT
    return Path(os.path.abspath(raw) + ".simvec")


def _simvec_version_cond(version_id: int) -> dict[str, Any]:
    """Version condition for one version; match values cross as strings."""
    return {
        "field": "version_id",
        "condition": {"Match": {"value": str(version_id)}},
    }


def _simvec_versions_cond(version_ids: list[int]) -> dict[str, Any]:
    """Version condition for a set of versions, searched in one pass.

    ``MatchAny`` compares payload values by type, so integer payloads must be
    sent as integers: a list of decimal strings matches nothing.
    """
    return {
        "field": "version_id",
        "condition": {"MatchAny": {"values": [int(v) for v in version_ids]}},
    }


def _simvec_scope_filter(version_cond: dict[str, Any], tenant_id: str | None) -> dict:
    """Version plus tenant scope as one filter.

    The default tenant owns two point shapes: those written with an explicit
    ``tenant_id="default"`` and legacy ones written before the field existed.
    A ``should`` group expresses that union exactly, which is why the default
    path needs no over-fetch and no payload round-trip. Non-default tenants are
    a plain equality condition. The engine does not read ``should`` as optional
    scoring the way Qdrant does, so the group narrows the result set here.
    """
    out: dict[str, Any] = {"must": [version_cond]}
    if not _tenant_scoped(tenant_id):
        return out
    wanted = _normalize_tenant_id(tenant_id)
    if wanted == "default":
        out["should"] = [
            {"field": "tenant_id", "condition": {"Match": {"value": wanted}}},
            {"field": "tenant_id", "condition": "IsNull"},
        ]
        return out
    out["must"].append(
        {"field": "tenant_id", "condition": {"Match": {"value": wanted}}}
    )
    return out


def _simvec_version_filter(
    version_id: int, tenant_id: str | None = None
) -> dict[str, Any]:
    """Filter for one version, scoped to a tenant when one is requested."""
    return _simvec_scope_filter(_simvec_version_cond(version_id), tenant_id)


def _simvec_versions_filter(
    version_ids: list[int], tenant_id: str | None = None
) -> dict[str, Any]:
    """Filter for a set of versions, scoped to a tenant when one is requested."""
    return _simvec_scope_filter(_simvec_versions_cond(version_ids), tenant_id)


class SimvecVecStore(VectorStore):
    """Local backend: single collection with payload-version filtering."""

    def __init__(
        self,
        root: str | Path,
        collection: str,
        *,
        lib: str | os.PathLike[str] | None = None,
        write_batch: int = _WRITE_BATCH,
        max_points: int | None = None,
        profile: VectorProfile | None = None,
    ) -> None:
        self.root = Path(os.fspath(root))
        self.collection = collection
        self.profile = (profile or VectorProfile()).for_backend("simvec")
        self.write_batch = max(1, int(write_batch))
        self.max_points = max_points
        self._engine = _open_simvec_engine(self.root, lib)

    def ensure_collection(self, session: MetaWriter, model: str, dim: int) -> None:
        """Create or verify the collection and register model metadata, mirroring the remote rebuild semantics.

        The live shape is read back from the engine for the dimension, while the
        stored profile decides index-tier drift; an existing collection always gets
        a payload-index replay so a missing filter index is repaired, not ignored.
        """
        stored_shape, _stored_tuning = _read_profile(session)
        if not self._engine.collection_exists(self.collection):
            self._create_collection(dim)
        else:
            try:
                cur = self._engine.collection_config(self.collection)
                cur_dim = cur.get("vector_size")
            except Exception:  # noqa: BLE001 — unreadable shape counts as mismatch, rebuilt below
                cur_dim = None
            if _needs_recreate(cur_dim, dim, stored_shape, self.profile):
                self._engine.delete_collection(self.collection)
                self._create_collection(dim)
        self._ensure_payload_indexes()
        _write_vec_meta(session, model, dim, self.profile)

    def apply_tuning(self) -> dict[str, Any]:
        """No in-place tuning exists locally: graph parameters are fixed at creation time."""
        return {}

    def optimize(self, *, wait: bool = True) -> dict[str, Any]:
        """Publish the graph now instead of waiting for the engine's 30 s maintenance tick.

        Ordering matters: compaction first frees slots and rewrites them, so a graph
        built afterwards cannot reference stale slots. The graph is only published once
        the live count reaches ``full_scan_threshold``, matching the engine's own
        promotion rule; below it, exact scan is both faster and exact.
        """
        out: dict[str, Any] = {"backend": "simvec", "collection": self.collection}
        if not self._engine.collection_exists(self.collection):
            out["skipped"] = "collection does not exist"
            return out
        if not wait:
            out["skipped"] = "the local engine only runs maintenance synchronously"
            return out
        out["compacted"] = int(self._engine.compact(self.collection))
        self._engine.drain_pending(self.collection)
        points = int(self._engine.count(self.collection))
        built = False
        threshold = (
            self.profile.full_scan_threshold if self.profile.index == "hnsw" else None
        )
        if (
            threshold is not None
            and points >= threshold
            and not self._engine.has_index(self.collection)
        ):
            built = bool(self._engine.build_index(self.collection))
            # Points appended while the graph was building are adopted by the drain
            self._engine.drain_pending(self.collection)
        out["index_built"] = built
        out["points"] = points
        out["has_index"] = bool(self._engine.has_index(self.collection))
        out["threshold"] = threshold
        return out

    def _collection_config(self, dim: int) -> dict[str, Any]:
        """Collection request for the configured profile; the tier decides the index payload."""
        config: dict[str, Any] = {
            "vector_size": dim,
            "distance": {
                "cosine": "Cosine",
                "euclid": "Euclid",
                "dot": "Dot",
                "manhattan": "Manhattan",
            }[self.profile.distance],
        }
        if self.profile.index == "flat":
            config["index"] = "Flat"
            return config
        hnsw: dict[str, Any] = {
            "m": self.profile.hnsw_m,
            "ef_construct": self.profile.hnsw_ef_construct,
            "full_scan_threshold": self.profile.full_scan_threshold,
            "ef_search": self.profile.ef_search,
        }
        if self.profile.max_indexing_threads:
            hnsw["max_indexing_threads"] = self.profile.max_indexing_threads
        # Left out when unset so the request matches what an engine default builds.
        if self.profile.stale_rebuild_ratio is not None:
            hnsw["stale_rebuild_ratio"] = self.profile.stale_rebuild_ratio
        # The tier enum is externally tagged, so the struct variant carries its name.
        config["index"] = {"Hnsw": hnsw}
        return config

    def _create_collection(self, dim: int) -> None:
        self._engine.create_collection(self.collection, self._collection_config(dim))
        self._ensure_payload_indexes()

    def _ensure_payload_indexes(self) -> None:
        """Replay the declared filter indexes; the engine rejects duplicates, so existing fields are skipped."""
        indexed = {
            str(item.get("field"))
            for item in self._engine.list_payload_indexes(self.collection)
        }
        for field in ("version_id", "library_id", "tenant_id"):
            if field in indexed:
                continue
            schema = "keyword" if field == "tenant_id" else "integer"
            self._engine.create_payload_index(self.collection, field, schema)

    def upsert_batch(
        self,
        points: list,
        *,
        wait: bool = True,
    ) -> None:
        """Batch-write document, library and version ids with vectors, idempotent overwrite; local writes are visible on return."""
        if not points:
            return
        if self.max_points is not None:
            _check_capacity(
                self.collection,
                int(self._engine.count(self.collection)),
                len(points),
                self.max_points,
            )
        for start in range(0, len(points), self.write_batch):
            chunk = points[start : start + self.write_batch]
            payload_batch = []
            for point in chunk:
                doc_id, library_id, version_id, embedding, tenant = _split_point(point)
                payload_batch.append(
                    {
                        "id": _simvec_id(doc_id),
                        "vector": list(embedding),
                        "payload": {
                            "library_id": library_id,
                            "version_id": version_id,
                            "tenant_id": tenant,
                        },
                    }
                )
            self._engine.upsert_batch(
                self.collection,
                payload_batch,
            )

    def delete_docs(self, doc_ids: list[int]) -> None:
        """Delete vector points for the given documents, cleaning up old points on single-page re-chunking."""
        if not doc_ids:
            return
        for start in range(0, len(doc_ids), self.write_batch):
            self._engine.delete_batch(
                self.collection,
                [_simvec_id(i) for i in doc_ids[start : start + self.write_batch]],
            )

    def delete_version(self, version_id: int, tenant_id: str | None = None) -> None:
        """Delete all vector points of a version, on re-crawl of that version.

        The tenant scope is part of the filter, so one pass deletes exactly the
        points a re-crawl invalidates; the default tenant keeps its legacy
        points (no ``tenant_id`` field) in scope.
        """
        self._engine.delete_by_filter(
            self.collection, _simvec_version_filter(version_id, tenant_id)
        )

    def _search_points(
        self, query_vec: list[float], *, k: int, query_filter: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """One nearest-neighbor pass over the engine, ids and scores only.

        A configured search-time ef goes through the general query entry, which
        accepts it per call; the collection shape therefore never carries a
        knob that a recall experiment would have to rebuild for.
        """
        ef = self.profile.search_ef
        if ef:
            return self._engine.search(
                self.collection,
                {
                    "vector": list(query_vec),
                    "limit": int(k),
                    "filter": query_filter,
                    "with_payload": False,
                    "with_vector": False,
                    "search_mode": {"KNN": {"k": int(k), "ef_search": int(ef)}},
                },
            )
        return self._engine.search_vector(
            self.collection,
            list(query_vec),
            int(k),
            query_filter=query_filter,
            with_payload=False,
            with_vector=False,
        )

    def search(
        self,
        query_vec: list[float],
        *,
        k: int,
        version_id: int,
        tenant_id: str | None = None,
    ) -> list[tuple[int, float]]:
        """Nearest-neighbor search filtered by version; returns document ids and cosine similarity in descending similarity order."""
        hits = self._search_points(
            query_vec,
            k=k,
            query_filter=_simvec_version_filter(version_id, tenant_id),
        )
        return [(_doc_id_from_simvec(h["id"]), float(h["score"])) for h in hits]

    def search_versions(
        self,
        query_vec: list[float],
        *,
        k: int,
        version_ids: list[int],
        tenant_id: str | None = None,
    ) -> list[tuple[int, float]]:
        """Same contract as :meth:`search` over a set of versions in one pass.

        One graph traversal replaces one per version: the versions ride in a
        single ``MatchAny`` condition, so the returned order is the merged order
        the caller would otherwise have to rebuild by hand.
        """
        if not version_ids:
            return []
        hits = self._search_points(
            query_vec,
            k=k,
            query_filter=_simvec_versions_filter(version_ids, tenant_id),
        )
        return [(_doc_id_from_simvec(h["id"]), float(h["score"])) for h in hits]

    def count(self, version_id: int, tenant_id: str | None = None) -> int:
        """Number of vector points in a version, for reconciliation against the embeddable subset."""
        return int(
            self._engine.count_by_filter(
                self.collection, _simvec_version_filter(version_id, tenant_id)
            )
        )

    def list_ids(
        self, version_id: int, *, batch: int = 512, tenant_id: str | None = None
    ) -> list[int]:
        """All vector point ids of a version, paged scroll for set-difference repair."""
        found: list[int] = []
        offset = None
        query_filter = _simvec_version_filter(version_id, tenant_id)
        while True:
            page = self._engine.scroll_by_filter(
                self.collection,
                query_filter,
                max(1, int(batch)),
                offset,
                with_payload=False,
                with_vector=False,
            )
            for point in page.get("points", []):
                found.append(_doc_id_from_simvec(point["id"]))
            offset = page.get("next_offset")
            if not offset:
                return found

    def diagnostics(self) -> dict[str, Any]:
        """Backend-neutral health snapshot for the local vector engine."""
        info: dict[str, Any] = {
            "backend": "simvec",
            "collection": self.collection,
            "root": str(self.root),
            "profile": self.profile.identity(),
            "profile_fingerprint": self.profile.fingerprint(),
            "tuning_fingerprint": self.profile.tuning_fingerprint(),
            "write_batch": self.write_batch,
            "max_points": self.max_points,
        }
        try:
            exists = self._engine.collection_exists(self.collection)
            info["collection_exists"] = exists
            if exists:
                info["points"] = int(self._engine.count_by_filter(self.collection, {}))
                # Whether the graph is published decides which search path serves reads
                info["has_index"] = bool(self._engine.has_index(self.collection))
                info["payload_indexes"] = sorted(
                    str(item.get("field"))
                    for item in self._engine.list_payload_indexes(self.collection)
                )
                try:
                    metrics = self._engine.collection_metrics(self.collection)
                except Exception:  # noqa: BLE001 — metrics are advisory; absence is not a failure
                    metrics = None
                if metrics:
                    info["metrics"] = metrics
            info["reachable"] = True
        except Exception as exc:  # noqa: BLE001 — diagnostics must not raise
            info["reachable"] = False
            info["error"] = str(exc)
        return info


_MEM_SIMVEC_ROOT: Path | None = None
