"""Shared gateway and vector wiring; no domain imports, only llm and store leaves.

This module is the single place where the vector backend is chosen: it reads the
vector settings once, derives the collection profile and name, and hands the
resulting store to the assembly layer. Exits and services never branch on the
backend themselves.
"""

from __future__ import annotations


def profile_from_settings(settings):
    """Collection profile from settings, split into the shape and tuning segments.

    Shape fields can only be applied when the collection is created, so drift there
    triggers a rebuild; tuning fields are rewritten in place by the remote backend.
    Local engine graph parameters sit in the shape segment because the engine fixes
    them at creation time.
    """
    from libref.store.vec_store import VectorProfile

    return VectorProfile(
        backend=str(settings.vector_backend),
        distance=str(settings.vector_distance),
        index=str(settings.simvec_index),
        hnsw_m=int(settings.simvec_hnsw_m),
        hnsw_ef_construct=int(settings.simvec_hnsw_ef_construct),
        full_scan_threshold=int(settings.simvec_full_scan_threshold),
        ef_search=int(settings.simvec_hnsw_ef_search),
        max_indexing_threads=settings.simvec_max_indexing_threads,
        stale_rebuild_ratio=settings.simvec_stale_rebuild_ratio,
        search_ef=settings.simvec_search_ef,
        qdrant_on_disk_vectors=settings.qdrant_on_disk_vectors,
        qdrant_on_disk_payload=settings.qdrant_on_disk_payload,
        qdrant_shard_number=settings.qdrant_shard_number,
        qdrant_replication_factor=settings.qdrant_replication_factor,
        qdrant_write_consistency_factor=getattr(
            settings, "qdrant_write_consistency_factor", None
        ),
        qdrant_hnsw_m=settings.qdrant_hnsw_m,
        qdrant_hnsw_ef_construct=settings.qdrant_hnsw_ef_construct,
        qdrant_full_scan_threshold=getattr(
            settings, "qdrant_full_scan_threshold", None
        ),
        qdrant_memmap_threshold_kb=getattr(
            settings, "qdrant_memmap_threshold_kb", None
        ),
        qdrant_indexing_threshold_kb=getattr(
            settings, "qdrant_indexing_threshold_kb", None
        ),
    )


def collection_name_from_settings(settings) -> str:
    """Collection name from the declared deployment identity, else from the database file."""
    from libref.store.vec_store import collection_for_deployment

    deployment = str(settings.deployment_id or settings.instance_id or "")
    return collection_for_deployment(
        str(settings.vector_collection), deployment, settings.db_path
    )


def build_gateway(settings):
    """Build the shared LLM gateway for the given settings."""
    from libref.crawler.http import (
        proxy_bypass_mounts,
        proxy_disabled,
        resolve_no_proxy_text,
        resolve_proxy_url,
    )
    from libref.llm import LlmGateway

    proxy = resolve_proxy_url(settings)
    mounts = None
    if proxy:
        no_proxy_text = resolve_no_proxy_text(settings)
        if proxy_disabled(no_proxy_text):
            proxy = None
        else:
            mounts = proxy_bypass_mounts(no_proxy_text)
    return LlmGateway(settings, proxy=proxy, mounts=mounts)


def build_store(settings):
    """Build only the vector store; health and maintenance commands need no embeddings."""
    from libref.store.vec_store import QdrantVecStore, SimvecVecStore, simvec_root_for

    collection = collection_name_from_settings(settings)
    profile = profile_from_settings(settings)
    write_batch = int(settings.vector_write_batch)
    max_points = settings.vector_max_points
    if settings.vector_backend == "simvec":
        return SimvecVecStore(
            simvec_root_for(settings.db_path, settings.simvec_dir),
            collection,
            lib=settings.simvec_lib,
            write_batch=write_batch,
            max_points=max_points,
            profile=profile,
        )
    return QdrantVecStore(
        settings.qdrant_url,
        collection,
        timeout=settings.qdrant_timeout,
        api_key=settings.qdrant_api_key,
        https=settings.qdrant_https,
        prefer_grpc=bool(settings.qdrant_grpc),
        grpc_port=int(settings.qdrant_grpc_port),
        prefix=settings.qdrant_prefix,
        pool_size=settings.qdrant_pool_size,
        search_hnsw_ef=settings.qdrant_search_hnsw_ef,
        search_exact=settings.qdrant_search_exact,
        write_batch=write_batch,
        max_points=max_points,
        profile=profile,
    )


def build_vector(settings, gateway=None):
    """Build vector store and embed function, returning (None, None, gateway) when disabled."""
    gw = gateway if gateway is not None else build_gateway(settings)
    embed = gw.embed_fn()
    if embed is None:
        return None, None, gw
    return build_store(settings), embed, gw
