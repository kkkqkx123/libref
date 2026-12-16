"""Operations commands: database, vectors, jobs, retention, serving."""

from __future__ import annotations

import argparse
import logging
import sys

from libref.cli.common import (
    _build_vector,
    _connect,
    _load_settings,
    _mcp_tools_overrides,
    applied_count,
    as_error,
)
from libref.config import (
    redacted_dict,
    resolve_config_file,
    settings_fingerprint,
    settings_sources,
)
from libref.errors import LibrefError, invalid_argument, unavailable
from libref.services.factory import build_maintenance_service
from libref.services.infra.jobs import JobManager, job_manager_kwargs
from libref.services.ops.review import ReviewService


def cmd_init_db(args: argparse.Namespace) -> int:
    settings = _load_settings(args)
    conn = _connect(settings)
    applied = applied_count(conn)
    conn.close()
    print(f"db ready at {settings.db_path} ({applied} migrations applied)")
    return 0


def cmd_smoke(args: argparse.Namespace) -> int:
    """Exercise the ingest chain against a temporary local site."""
    import threading
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    from libref.services.docs.ingest import IngestService

    pages: dict[str, tuple[str, str]] = {
        "/sitemap.xml": (
            (
                '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                "<url><loc>PLACE/a.html</loc></url><url><loc>PLACE/b.md</loc></url></urlset>"
            ),
            "application/xml",
        ),
        "/a.html": (
            (
                "<html><head><title>A</title></head><body><main><h1>Guide</h1>"
                "<p>smoke install libref here</p></main></body></html>"
            ),
            "text/html",
        ),
        "/b.md": ("# Guide\n\nsmoke markdown body\n", "text/markdown"),
    }

    class Handler(SimpleHTTPRequestHandler):
        base = ""

        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            entry = pages.get(self.path)
            if entry is None:
                self.send_response(404)
                self.end_headers()
                return
            body, ctype = entry
            data = body.replace("PLACE", self.base).encode()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_HEAD(self) -> None:
            entry = pages.get(self.path)
            if entry is None:
                self.send_response(404)
                self.end_headers()
                return
            _body, ctype = entry
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.end_headers()

    settings = _load_settings(args)
    conn = _connect(settings)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Handler.base = f"http://127.0.0.1:{server.server_port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        counts = IngestService(settings, conn).scrape_docs(
            "smoke", "1.0", f"{base}/sitemap.xml"
        )
    finally:
        server.shutdown()
        thread.join(timeout=2)
        conn.close()
    for outcome, n in counts.items():
        print(f"{outcome}: {n}")
    ok = counts.get("stored", 0) >= 1
    print("smoke: ok" if ok else "smoke: empty")
    return 0 if ok else 1


def cmd_reembed(args: argparse.Namespace) -> int:
    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        vec_store, embed = _build_vector(settings)
        if vec_store is None or embed is None:
            raise unavailable("embedding is not configured (missing key)")
        svc, _gw = build_maintenance_service(
            conn, settings, vec_store=vec_store, embed=embed
        )
        out = svc.reembed_library(
            args.library,
            args.version,
            ecosystem=args.ecosystem,
        )
    finally:
        conn.close()
    print(f"docs: {out['docs']} upserted: {out['upserted']}")
    return 0


def cmd_reconcile(args: argparse.Namespace) -> int:
    import asyncio as _asyncio

    from libref.services.ops.maintenance import reconcile_version
    from libref.services.registry.libraries import mining_version_ids

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        vec_store, embed = _build_vector(settings)
        if vec_store is None or embed is None:
            raise unavailable("embedding is not configured (missing key)")
        vids = mining_version_ids(conn, args.library, args.version, args.ecosystem)
        if len(vids) != 1:
            raise invalid_argument("library version must resolve to a single version")
        out = _asyncio.run(reconcile_version(conn, settings, vec_store, embed, vids[0]))
    finally:
        conn.close()
    print(
        f"sqlite: {out['sqlite_embeddable']} vector_before: {out['vector_before']} "
        f"missing: {out['missing']} orphans: {out['orphans']} "
        f"upserted: {out['upserted']} rebuilt: {out['rebuilt']}"
    )
    return 0


def cmd_fts_rebuild(args: argparse.Namespace) -> int:
    from libref.services.ops.maintenance import rebuild_fts

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        out = rebuild_fts(conn)
    finally:
        conn.close()
    print(
        f"documents: {out['documents']} sampled: {out['sampled']} "
        f"missing: {out['missing']} in_sync: {out['in_sync']}"
    )
    return 0 if out["in_sync"] else 1


def cmd_fts_check(args: argparse.Namespace) -> int:
    from libref.services.ops.maintenance import check_fts

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        out = check_fts(conn)
    finally:
        conn.close()
    print(
        f"documents: {out['documents']} triggers: {out['triggers']} "
        f"sampled: {out['sampled']} missing: {out['missing']} "
        f"in_sync: {out['in_sync']}"
    )
    return 0 if out["in_sync"] else 1


def cmd_vectors_status(args: argparse.Namespace) -> int:
    import json as _json

    from libref.services.infra.vectors import build_store
    from libref.store.vec_store import close_simvec_engines

    settings = _load_settings(args)
    try:
        info = build_store(settings).diagnostics()
    finally:
        close_simvec_engines()
    print(_json.dumps(info, ensure_ascii=False, indent=2, sort_keys=True))
    # Reachability is the health signal; a missing collection is a first-run state,
    # not a failure, so the command reports it without failing the probe.
    return 0 if info.get("reachable") else 1


def cmd_vectors_optimize(args: argparse.Namespace) -> int:
    import json as _json

    from libref.services.infra.vectors import build_store
    from libref.store.vec_store import close_simvec_engines

    settings = _load_settings(args)
    try:
        out = build_store(settings).optimize(wait=True)
    finally:
        close_simvec_engines()
    print(_json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    conn = _connect(_load_settings(args))
    try:
        svc = ReviewService(conn)
        action = args.review_action
        try:
            if action == "list":
                result = svc.apply(action, limit=args.limit)
            else:
                result = svc.apply(action, args.entity_id)
        except ValueError as exc:
            text = str(exc)
            if "cannot transition" in text or "cannot reopen" in text:
                raise LibrefError("review_conflict", text) from exc
            raise as_error(exc) from exc
        if action == "list":
            for r in result:
                print(
                    f"{r['entity_id']} {r['confidence']} {r['callee']} "
                    f"{r['caller_file']}:{r['line_start']}-{r['line_end']}"
                )
            return 0
    finally:
        conn.close()
    print("ok")
    return 0


def cmd_job_show(args: argparse.Namespace) -> int:
    import json as _json

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        mgr = JobManager(conn, **job_manager_kwargs(settings))
        if getattr(args, "list", False) or getattr(args, "job_id", None) is None:
            out = mgr.show(None, limit=args.limit)
            for job in out["jobs"]:
                print(
                    f"{job['id']} {job['kind']} {job['status']} {job['finished_at'] or ''}"
                )
            return 0
        out = mgr.show(args.job_id)
        print(
            f"job {out['id']} {out['status']}"
            + (f" error={out['error']}" if out.get("error") else "")
        )
        if out.get("result"):
            print(f"result: {_json.dumps(out['result'], ensure_ascii=False)[:2000]}")
            if args.full:
                print(_json.dumps(out["result"], ensure_ascii=False))
        if out.get("finished_at"):
            print(f"finished_at: {out['finished_at']}")
        return 0
    finally:
        conn.close()


def cmd_purge(args: argparse.Namespace) -> int:
    from libref.services.ops.retention import purge_version

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        vec_store, _embed = _build_vector(settings)
        out = purge_version(
            conn,
            args.library,
            args.version,
            ecosystem=getattr(args, "ecosystem", None),
            repos_dir=settings.repos_dir,
            snapshot_root=settings.snapshot_dir,
            vec_store=vec_store,
        )
    except ValueError as exc:
        raise as_error(exc) from exc
    finally:
        conn.close()
    for key, value in out.items():
        print(f"{key}: {value}")
    return 0


def cmd_deletions(args: argparse.Namespace) -> int:
    import json as _json

    from libref.services.ops.retention import list_deletions, prune_expired_logs

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        if getattr(args, "prune", False):
            ttl = getattr(args, "ttl_days", None)
            if ttl is None:
                ttl = float(settings.deletion_log_ttl_days)
            removed = prune_expired_logs(conn, float(ttl))
            print(f"pruned: {removed}")
            return 0
        rows = list_deletions(conn, limit=int(getattr(args, "limit", 50)))
        if not rows:
            print("(no deletions)")
            return 0
        for row in rows:
            print(
                f"{row['id']} {row['ecosystem']}:{row['library']} {row['version']} {row['reason']} {row['created_at']}"
            )
            if getattr(args, "full", False):
                print(f"    {_json.dumps(row['detail'], ensure_ascii=False)[:1000]}")
        return 0
    finally:
        conn.close()


def cmd_role_audit(args: argparse.Namespace) -> int:
    """Report principals whose role combination breaks separation of duties."""
    import json as _json

    from libref.services.infra.auth import scan_role_conflicts, separation_advice

    settings = _load_settings(args)
    conn = _connect(settings)
    try:
        conflicts = scan_role_conflicts(conn)
    finally:
        conn.close()
    if getattr(args, "json", False):
        print(_json.dumps(conflicts, ensure_ascii=False, indent=2))
        return 1 if conflicts and getattr(args, "strict", False) else 0
    if not conflicts:
        print("(no role conflicts)")
        return 0
    for row in conflicts:
        groups = " | ".join("+".join(group) for group in row["groups"])
        print(
            f"{row['principal_id']} {row['tenant_id']}/{row['name']}"
            f" roles={','.join(row['roles'])} conflicting={groups}"
        )
        for plan in separation_advice(row["roles"]):
            print(
                f"    split: --principal {row['principal_id']}"
                f" --keep {plan['keep']}  (moves {','.join(plan['move'])})"
            )
    print(
        f"total: {len(conflicts)} principal(s); split the roles across separate"
        " principals to restore separation of duties"
    )
    return 1 if getattr(args, "strict", False) else 0


def cmd_role_split(args: argparse.Namespace) -> int:
    """Split one conflicting principal into a kept role plus new principals."""
    import json as _json

    from libref.services.infra.auth import dev_principal, split_role_conflict
    from libref.services.ops.audit import write_audit

    settings = _load_settings(args)
    conn = _connect(settings)
    caller = dev_principal(settings)
    try:
        result = split_role_conflict(
            conn,
            caller=caller,
            settings=settings,
            principal_id=int(args.principal),
            keep_role=str(args.keep),
            new_name=getattr(args, "name", None),
            dry_run=bool(getattr(args, "dry_run", False)),
        )
        if not result["dry_run"]:
            write_audit(
                conn,
                tenant_id=result["tenant_id"],
                principal_id=None,
                action="roles.split",
                target=f"{result['principal_id']}->{len(result['new_principals'])}",
            )
    except ValueError as exc:
        raise as_error(exc) from exc
    finally:
        conn.close()
    if getattr(args, "json", False):
        print(_json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    kept = ",".join(result["kept_roles"])
    moved = ",".join(result["moved_roles"])
    if result["dry_run"]:
        print(
            f"dry run: principal {result['principal_id']} keeps {kept}; moves {moved}"
        )
        for index, chunk in enumerate(result["planned"]):
            print(f"  would create principal #{index + 1} roles={','.join(chunk)}")
        print("no changes written")
        return 0
    print(f"principal {result['principal_id']} keeps {kept}; moved {moved}")
    for part in result["new_principals"]:
        print(
            f"  principal {part['principal_id']} {part['name']}"
            f" roles={','.join(part['roles'])}"
        )
        print(f"    key {part['key_id']}: {part['key']}")
    print("store these keys now: the plaintext is not retrievable later")
    return 0


def cmd_config_show(args: argparse.Namespace) -> int:
    import json as _json

    settings = _load_settings(args)
    path = resolve_config_file(getattr(args, "config", None))
    overrides: dict = {}
    if getattr(args, "log_level", None) is not None:
        overrides["log_level"] = args.log_level
    if getattr(args, "log_file", None) is not None:
        overrides["log_file"] = args.log_file
    if getattr(args, "log_format", None) is not None:
        overrides["log_format"] = args.log_format
    if getattr(args, "debug", False):
        overrides["retrieval_debug"] = True
    sources = settings_sources(getattr(args, "config", None), overrides)
    print(
        _json.dumps(
            {
                "file": str(path) if path is not None else "",
                "fingerprint": settings_fingerprint(settings),
                "settings": redacted_dict(settings),
                "sources": sources,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def _startup_auth_state(settings, conn) -> bool:
    """Whether identity rows already exist for enforced boot checks."""
    try:
        row = conn.execute("SELECT id FROM principals LIMIT 1").fetchone()
        return row is not None
    except Exception:  # noqa: BLE001 — missing tables count as no principals
        return False


def _ensure_bootstrap(settings, conn) -> None:
    """Idempotently create the platform administrator from the bootstrap key."""
    if str(settings.auth_mode or "enforced") != "enforced":
        return
    raw = settings.bootstrap_admin_key
    if _startup_auth_state(settings, conn) or not raw:
        return
    from libref.services.infra.auth import bootstrap_admin

    bootstrap_admin(conn, str(raw), settings)


def _warn_role_conflicts(conn) -> None:
    """Report stale role combinations without blocking the boot.

    Blocking would turn an existing database into an outage on upgrade; the
    combination is a compliance defect, not an unsafe runtime state.
    """
    from libref.services.infra.auth import scan_role_conflicts

    try:
        conflicts = scan_role_conflicts(conn)
    except Exception:  # noqa: BLE001 — advisory check must never block startup
        return
    if not conflicts:
        return
    print(
        f"security warning: {len(conflicts)} principal(s) break separation of duties;"
        " run `libref role-audit` for details",
        file=sys.stderr,
    )


def _prepare_auth(
    host: str, settings, conn, *, has_principals: bool | None = None
) -> None:
    """Bootstrap identity and validate startup; raise on unsafe configuration."""
    from libref.services.infra.auth import check_startup

    try:
        _ensure_bootstrap(settings, conn)
        present = (
            _startup_auth_state(settings, conn)
            if has_principals is None
            else has_principals
        )
        check_startup(
            host,
            auth_mode=str(settings.auth_mode or "enforced"),
            bootstrap_key=settings.bootstrap_admin_key,
            has_principals=present,
        )
    except Exception as exc:
        raise LibrefError(
            "config_refresh_failed", f"startup check failed: {exc}"
        ) from exc
    _warn_role_conflicts(conn)


def _use_local_principal(settings) -> None:
    """Grant the trusted stdio operator a local platform principal."""
    from libref.services.infra.auth import current_principal, dev_principal

    current_principal.set(dev_principal(settings))


def cmd_serve_mcp(args: argparse.Namespace) -> int:
    """Serve MCP over stdio; HTTP MCP is always the combined serve command."""
    return _serve_stdio(args)


def _verify_fingerprint(settings, conn) -> None:
    """Refuse to serve when this replica's settings diverge from the fleet."""
    from libref.services.infra.runtime import check_config_fingerprint

    if not check_config_fingerprint(conn, settings):
        raise LibrefError(
            "config_refresh_failed",
            "settings fingerprint diverges from the shared control plane; "
            "refusing to serve",
        )


def _drain_and_close(settings, conn) -> None:
    """Graceful exit for serving commands: drain in-flight jobs, release storage."""
    from libref.services.infra.jobs import JobManager, job_manager_kwargs
    from libref.services.infra.runtime import drain

    try:
        drain(
            JobManager(conn, **job_manager_kwargs(settings)),
            timeout=float(settings.drain_timeout),
        )
    except Exception:
        logging.getLogger(__name__).debug("drain on shutdown failed", exc_info=True)
    conn.close()


def _serve_stdio(args: argparse.Namespace) -> int:
    """Assemble the shared stdio MCP runtime for both serving commands."""
    from libref.mcp_server import build_mcp_server
    from libref.services.infra.context import build_context

    settings = _load_settings(args, _mcp_tools_overrides(args))
    conn = _connect(settings, check_same_thread=False)
    try:
        _prepare_auth("127.0.0.1", settings, conn, has_principals=True)
        _verify_fingerprint(settings, conn)
        ctx = build_context(settings)
        _use_local_principal(settings)
        mcp = build_mcp_server(conn, settings, context=ctx)
        mcp.run("stdio")
    finally:
        _drain_and_close(settings, conn)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    """Single combined serving: Web routes plus MCP mounted at the same port."""
    if getattr(args, "stdio", False):
        return _serve_stdio(args)
    import uvicorn
    from starlette.middleware.cors import CORSMiddleware
    from starlette.routing import Mount

    from libref.services.infra.context import build_context
    from libref.web.middleware import AuthMiddleware

    settings = _load_settings(args, _mcp_tools_overrides(args))
    host = getattr(args, "host", None) or settings.web_host
    port = getattr(args, "port", None) or settings.web_port
    conn = _connect(settings, check_same_thread=False)
    try:
        _prepare_auth(host, settings, conn)
        ctx = build_context(settings)
        from libref.mcp_server import build_mcp_server as _build_mcp
        from libref.web import build_web_app as _build_web

        gateway = ctx.gateway
        web_app = _build_web(
            conn,
            settings,
            vec_store=ctx.vec_store,
            embed=ctx.embed,
            rerank=gateway.rerank_fn() if gateway else None,
            chat=gateway.chat_fn() if gateway else None,
            context=ctx,
        )
        mcp = _build_mcp(conn, settings, context=ctx)
        transport_kwargs: dict = {}
        allowed_hosts = list(settings.allowed_hosts or [])
        allowed_origins = list(settings.allowed_origins or [])
        if allowed_hosts or allowed_origins:
            from mcp.server.transport_security import TransportSecuritySettings

            from libref.services.infra.auth import is_loopback_host

            hosts = list(allowed_hosts)
            if not hosts and is_loopback_host(host):
                hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
            if not hosts:
                hosts = [f"{host}:*"]
            transport_kwargs["transport_security"] = TransportSecuritySettings(
                allowed_hosts=hosts,
                allowed_origins=allowed_origins,
            )
        transport_kwargs["host"] = host
        mcp_path = str(settings.mcp_path or "/mcp")
        mcp_starlette = mcp.streamable_http_app(
            streamable_http_path=mcp_path, **transport_kwargs
        )
        routes = list(getattr(web_app, "routes", []))
        routes.append(Mount("/", app=mcp_starlette))
        from contextlib import asynccontextmanager as _acm

        @_acm
        async def _lifespan(_app):
            async with mcp.session_manager.run():
                worker_conn = ctx.connect(check_same_thread=False)
                try:
                    from libref.services.code.code_ingest import (
                        INDEX_REPO_JOB_KIND,
                        build_repo_runner,
                    )
                    from libref.services.code.mining_refresh import (
                        INDUCE_LABELS_JOB_KIND,
                        MINE_PATTERNS_JOB_KIND,
                        build_induce_runner,
                        build_mine_runner,
                    )
                    from libref.services.docs.scrape_jobs import (
                        SCRAPE_JOB_KIND,
                        build_scrape_runner,
                    )
                    from libref.services.infra.jobs import (
                        JobManager,
                        job_manager_kwargs,
                    )
                    from libref.services.ops.index_requests import (
                        build_index_request_runner,
                    )

                    mgr = JobManager(worker_conn, **job_manager_kwargs(settings))
                    mgr.recover(requeue=True)
                    scrape_runner = build_scrape_runner(
                        settings,
                        worker_conn,
                        vec_store=ctx.vec_store,
                        embed=ctx.embed,
                        mgr=mgr,
                    )
                    repo_runner = build_repo_runner(
                        settings,
                        worker_conn,
                        vec_store=ctx.vec_store,
                        embed=ctx.embed,
                        mgr=mgr,
                    )
                    mine_runner = build_mine_runner(settings, worker_conn)
                    induce_runner = build_induce_runner(settings, worker_conn)

                    async def dispatch(job):
                        if job.kind == SCRAPE_JOB_KIND:
                            return await scrape_runner(job)
                        if job.kind == INDEX_REPO_JOB_KIND:
                            return await repo_runner(job)
                        if job.kind == MINE_PATTERNS_JOB_KIND:
                            return await mine_runner(job)
                        if job.kind == INDUCE_LABELS_JOB_KIND:
                            return await induce_runner(job)
                        raise ValueError(f"unsupported job kind: {job.kind}")

                    mgr.start_worker(
                        build_index_request_runner(
                            settings, worker_conn, dispatch, jobs=mgr
                        )
                    )
                    try:
                        yield
                    finally:
                        mgr.stop_worker()
                finally:
                    try:
                        worker_conn.close()
                    except Exception:  # noqa: BLE001, S110 — best effort
                        pass

        from starlette.applications import Starlette as _Starlette

        combined = _Starlette(routes=routes, lifespan=_lifespan)
        combined.state.context = ctx
        combined.state.settings = settings
        combined.add_middleware(AuthMiddleware, context=ctx)
        # CORS wraps Auth so browser preflight receives allowed-origin headers.
        combined.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_methods=["*"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Last-Event-ID",
                "Mcp-*",
                "*",
            ],
            expose_headers=["Mcp-Session-Id", "x-request-id"],
        )
        # Flattened web routes bypass the inner app stack, so the combined app
        # must restore the FastAPI route invariant and the SPA fallback itself.
        from fastapi.middleware.asyncexitstack import AsyncExitStackMiddleware

        combined.add_middleware(AsyncExitStackMiddleware)
        from libref.web.spa import SpaMiddleware, spa_dir_for

        spa_directory = spa_dir_for(settings)
        if spa_directory is not None:
            combined.add_middleware(
                SpaMiddleware,
                directory=spa_directory,
                mcp_prefix=str(settings.mcp_path or "/mcp"),
                api_paths={
                    str(getattr(route, "path", ""))
                    for route in routes
                    if getattr(route, "path", "")
                },
            )
        if int(settings.web_workers) != 1:
            raise LibrefError(
                "unavailable",
                "web_workers above 1 needs an import-string app; run multiple "
                "processes behind the reverse proxy instead",
            )
        uvicorn.run(
            combined,
            host=host,
            port=port,
            log_level=str(settings.log_level).lower(),
            workers=int(settings.web_workers),
            access_log=bool(settings.web_access_log),
            timeout_keep_alive=int(settings.web_timeout_keepalive_seconds),
        )
        return 0
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001, S110 — best effort
            pass


def cmd_job_cancel(args: argparse.Namespace) -> int:
    import sys as _sys4

    from libref.services.infra.jobs import JobManager as _JM

    conn = _connect(_load_settings(args))
    try:
        try:
            _JM(conn).cancel(int(args.job_id))
        except ValueError:
            print(f"(unknown job: {args.job_id})", file=_sys4.stderr)
            return 1
    finally:
        conn.close()
    print("ok")
    return 0
