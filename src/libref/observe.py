"""Runtime logging with request context; secrets and query bodies never log."""

from __future__ import annotations

import contextvars
import json
import logging
import logging.handlers
import sys
import time
from pathlib import Path

from libref.config import setting_or_default

_configured_fingerprint: str | None = None

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "libref_request_id", default=""
)
principal_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "libref_principal", default=""
)
tenant_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "libref_tenant", default=""
)
route_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "libref_route", default=""
)
status_var: contextvars.ContextVar[int] = contextvars.ContextVar(
    "libref_status", default=0
)
duration_var: contextvars.ContextVar[int] = contextvars.ContextVar(
    "libref_duration_ms", default=0
)


def _normalize_level(raw: object) -> int:
    name = str(raw or "WARNING").upper()
    return {
        "DEBUG": logging.DEBUG,
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
    }.get(name, logging.WARNING)


def _text_formatter() -> logging.Formatter:
    return logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_var.get(""),
            "principal_id": principal_var.get(""),
            "tenant_id": tenant_var.get(""),
            "route": route_var.get(""),
            "status": status_var.get(0),
            "duration_ms": duration_var.get(0),
        }
        try:
            return json.dumps(payload, ensure_ascii=False)
        except TypeError, ValueError:
            return json.dumps(
                {
                    "time": payload["time"],
                    "level": payload["level"],
                    "logger": payload["logger"],
                    "message": str(record.msg)[:500],
                }
            )


_managed_handlers: list[logging.Handler] = []


def _our_handlers() -> list[logging.Handler]:
    return list(_managed_handlers)


def setup_logging(settings) -> None:
    """Initialize logging from the effective config; idempotent and never raises."""
    global _configured_fingerprint
    try:
        level = _normalize_level(setting_or_default(settings, "log_level"))
        use_json = (
            str(setting_or_default(settings, "log_format") or "text").lower() == "json"
        )
        log_file = setting_or_default(settings, "log_file")
        log_max_bytes = int(setting_or_default(settings, "log_max_bytes"))
        log_backup_count = int(setting_or_default(settings, "log_backup_count"))
        fingerprint = (
            f"{level}|{use_json}|{log_file}|{log_max_bytes}|{log_backup_count}"
        )
        if fingerprint == _configured_fingerprint:
            return
        for handler in _our_handlers():
            try:
                logging.root.removeHandler(handler)
                handler.close()
            except Exception:  # noqa: BLE001, S112 — failing to clean up old output does not block
                continue
        _managed_handlers.clear()
        formatter: logging.Formatter = (
            _JsonFormatter() if use_json else _text_formatter()
        )
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        logging.root.addHandler(stream)
        _managed_handlers.append(stream)
        if log_file is not None:
            try:
                path = Path(log_file).expanduser()
                if not path.is_absolute():
                    path = Path.cwd() / path
                path.parent.mkdir(parents=True, exist_ok=True)
                file_handler = logging.handlers.RotatingFileHandler(
                    path,
                    maxBytes=max(0, log_max_bytes),
                    backupCount=max(0, log_backup_count),
                    encoding="utf-8",
                )
                file_handler.setFormatter(formatter)
                logging.root.addHandler(file_handler)
                _managed_handlers.append(file_handler)
            except OSError:
                logging.getLogger(__name__).warning("log file unavailable, stderr only")
        logging.root.setLevel(level)
        _configured_fingerprint = fingerprint
    except Exception:  # noqa: BLE001, S110 — logging assembly never blocks business
        pass
