"""Read-only documentation probe: discovery shape without fetching bodies.

Runs the same seeder and scope filter as the ingest path but stops before
any page fetch, clean, or store. Used by agents and humans to confirm the
range before submitting a scrape job.
"""

from __future__ import annotations

import asyncio
import json as _json
import re
import time as _time
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from pydantic import BaseModel
from selectolax.lexbor import LexborHTMLParser

from libref.crawler import RobotsChecker, UrlSeeder
from libref.services.docs.scrape_plan import plan_targets


class PrefixGroup(BaseModel):
    prefix: str
    count: int


class SampleFetch(BaseModel):
    url: str
    status: int | None = None
    content_type: str = ""
    title: str = ""
    error: str = ""
    outlink_total: int = 0
    outlink_external: int = 0
    external_domains: list[str] = []
    head_truncated: bool = False


class PageCodeStats(BaseModel):
    url: str
    blocks: int = 0
    languages: dict[str, int] = {}
    parsable: bool = False
    usage_marked: bool = False
    over_budget: bool = False


class DocProbe(BaseModel):
    start_url: str
    source: str
    total_discovered: int
    accepted: int
    rejected: int
    truncated: bool
    failed: bool
    cross_site: int
    max_pages: int | None = None
    budget_exceeded: bool = False
    follow_links: bool = False
    follow_expansion_unknown: bool = False
    prefix_groups: list[PrefixGroup] = []
    samples: list[str] = []
    sample_details: list[SampleFetch] = []
    errors: dict[str, str] = {}
    code_stats: list[PageCodeStats] = []
    language_distribution: dict[str, int] = {}
    usage_marked_pages: list[str] = []
    code_budget_hint: str = ""


_DOC_PROBE_CACHE: dict[str, tuple[float, DocProbe]] = {}
_DOC_PROBE_CACHE_CAP = 64


def _doc_cache_key(
    start_url: str,
    scope: dict[str, Any] | None,
    limit: int,
    fetch_limit: int,
    max_pages: int | None,
    prefilter: bool,
) -> str:
    try:
        scope_text = _json.dumps(
            scope or {}, sort_keys=True, ensure_ascii=False, default=str
        )
    except TypeError, ValueError:
        scope_text = str(scope)
    return "\0".join(
        (
            start_url,
            scope_text,
            str(limit),
            str(fetch_limit),
            str(max_pages),
            str(bool(prefilter)),
        )
    )


def _doc_cache_get(key: str, ttl_hours: float) -> DocProbe | None:
    hit = _DOC_PROBE_CACHE.get(key)
    if hit is None:
        return None
    stored_at, probe = hit
    if ttl_hours <= 0 or _time.time() - stored_at > ttl_hours * 3600:
        _DOC_PROBE_CACHE.pop(key, None)
        return None
    return probe


def _doc_cache_put(key: str, probe: DocProbe) -> None:
    while len(_DOC_PROBE_CACHE) >= _DOC_PROBE_CACHE_CAP:
        oldest = next(iter(_DOC_PROBE_CACHE))
        del _DOC_PROBE_CACHE[oldest]
    _DOC_PROBE_CACHE[key] = (_time.time(), probe)


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_HEAD_READ_LIMIT = 65536


def _title_of(head: bytes) -> str:
    text = head.decode("utf-8", "ignore")
    match = _TITLE_RE.search(text)
    if match is None:
        return ""
    return " ".join(match.group(1).split())


def _head_links(head: bytes, url: str) -> tuple[int, int, list[str]]:
    """Outlink preview over the downloaded head bytes; truncation makes counts a lower bound."""
    try:
        tree = LexborHTMLParser(head.decode("utf-8", "ignore"))
    except Exception:  # noqa: BLE001 — unparsable heads yield zero links
        return 0, 0, []
    host = urlsplit(url).netloc.lower()
    try:
        nodes = tree.css("a[href]")
    except Exception:  # noqa: BLE001 — link collection is best-effort
        return 0, 0, []
    seen: set[str] = set()
    domains: dict[str, int] = {}
    external = 0
    for node in nodes:
        href = ((node.attributes or {}).get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "data:", "javascript:")):
            continue
        absolute = urljoin(url, href).split("#", 1)[0]
        try:
            parts = urlsplit(absolute)
        except ValueError:
            continue
        if parts.scheme not in ("http", "https") or not parts.netloc:
            continue
        if absolute in seen:
            continue
        seen.add(absolute)
        domain = parts.netloc.lower()
        if domain != host:
            external += 1
            domains[domain] = domains.get(domain, 0) + 1
    ranked = sorted(domains.items(), key=lambda item: (-item[1], item[0]))
    return len(seen), external, [name for name, _ in ranked[:5]]


async def _fetch_sample_heads(
    client: httpx.AsyncClient, urls: list[str], *, timeout_s: float
) -> tuple[list[SampleFetch], list[PageCodeStats]]:
    """Bounded head read per URL; per-URL failures are recorded, never raised."""
    slots: list[SampleFetch | None] = [None] * len(urls)
    stats: list[PageCodeStats | None] = [None] * len(urls)
    semaphore = asyncio.Semaphore(4)

    async def _one(index: int, url: str) -> None:
        async with semaphore:
            try:
                async with client.stream(
                    "GET",
                    url,
                    headers={"Range": "bytes=0-65535"},
                    timeout=timeout_s,
                    follow_redirects=True,
                ) as response:
                    content_type = (
                        response.headers.get("content-type", "").split(";")[0].strip()
                    )
                    head = b""
                    async for chunk in response.aiter_bytes(8192):
                        head += chunk
                        if len(head) >= _HEAD_READ_LIMIT:
                            break
                title = _title_of(head) if "html" in content_type else ""
                total, ext, domains = (
                    _head_links(head, url) if "html" in content_type else (0, 0, [])
                )
                slots[index] = SampleFetch(
                    url=url,
                    status=response.status_code,
                    content_type=content_type,
                    title=title,
                    outlink_total=total,
                    outlink_external=ext,
                    external_domains=domains,
                    head_truncated=len(head) >= _HEAD_READ_LIMIT,
                )
                stats[index] = _code_stats_of(url, head, content_type, title)
            except Exception as exc:  # noqa: BLE001 — per-URL failures are recorded, never raised
                slots[index] = SampleFetch(
                    url=url, error=f"{type(exc).__name__}: {exc}"
                )
                stats[index] = PageCodeStats(url=url)

    await asyncio.gather(*(_one(i, u) for i, u in enumerate(urls)))
    return (
        [
            item if item is not None else SampleFetch(url=url)
            for item, url in zip(slots, urls)
        ],
        [
            item if item is not None else PageCodeStats(url=url)
            for item, url in zip(stats, urls)
        ],
    )


_USAGE_TITLE_KEYWORDS = (
    "usage",
    "quickstart",
    "quick start",
    "example",
    "tutorial",
    "guide",
    "getting started",
    "get started",
    "how to",
    "cookbook",
    "\u7528\u6cd5",
    "\u793a\u4f8b",
    "\u5feb\u901f",
    "\u6559\u7a0b",
    "\u6307\u5357",
)
_FENCE_RE = re.compile(rb"```(\w[^\n`]*)?\n")


def _usage_marked(title: str, url: str) -> bool:
    """Headings or paths carrying usage-class keywords."""
    haystack = f"{title} {url}".lower()
    return any(keyword in haystack for keyword in _USAGE_TITLE_KEYWORDS)


def _code_stats_of(
    url: str, head: bytes, content_type: str, title: str
) -> PageCodeStats:
    """Per-page code-block counts plus language spread from bounded head bytes."""
    blocks = 0
    languages: dict[str, int] = {}
    parsable = False
    text = head.decode("utf-8", "ignore")
    if "html" in content_type:
        try:
            tree = LexborHTMLParser(text)
            pres = list(tree.css("pre"))
            codes = list(tree.css("code[class*='language-']"))
            blocks = len(pres)
            for node in codes:
                for cls in str((node.attributes or {}).get("class") or "").split():
                    if cls.startswith("language-"):
                        lang = cls.removeprefix("language-").strip().lower()
                        if lang:
                            languages[lang] = languages.get(lang, 0) + 1
            parsable = True
        except Exception:  # noqa: BLE001 — unparsable heads count zero blocks
            parsable = False
    else:
        fences = _FENCE_RE.findall(head)
        blocks = len(fences)
        for raw in fences:
            lang = raw.decode("utf-8", "ignore").strip().lower()
            if lang:
                languages[lang] = languages.get(lang, 0) + 1
        parsable = blocks > 0
    marked = _usage_marked(title, url)
    return PageCodeStats(
        url=url,
        blocks=int(blocks),
        languages=languages,
        parsable=bool(parsable and blocks > 0),
        usage_marked=marked,
        over_budget=len(head) >= _HEAD_READ_LIMIT,
    )


def _prefix_groups(urls: list[str], limit: int = 20) -> list[PrefixGroup]:
    counts: dict[str, int] = {}
    for url in urls:
        try:
            path = urlsplit(url).path or "/"
        except ValueError:
            continue
        segments = [s for s in path.split("/") if s]
        if not segments:
            key = "/"
        elif len(segments) == 1:
            key = segments[0]
        else:
            key = "/".join(segments[:2])
        counts[key] = counts.get(key, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [PrefixGroup(prefix=k, count=v) for k, v in ranked[:limit]]


async def probe_docs_async(
    conn,
    settings,
    start_url: str,
    *,
    scope: dict[str, Any] | None = None,
    sample_limit: int | None = None,
    fetch_sample_limit: int | None = None,
    max_pages: int | None = None,
    prefilter: bool = False,
) -> DocProbe:
    """Discover and filter only, plus an optional bounded head fetch per sample.

    Never writes domain tables; the head fetch exists only to confirm titles
    and content types before submitting a scrape job.
    """
    from libref.crawler.http import build_async_client

    if not start_url.strip():
        raise ValueError("start_url is empty")
    if max_pages is not None and (
        not isinstance(max_pages, int) or isinstance(max_pages, bool) or max_pages < 1
    ):
        raise ValueError("max_pages must be a positive integer")
    limit = sample_limit if sample_limit is not None else settings.probe_sample_limit
    fetch_total = (
        fetch_sample_limit
        if fetch_sample_limit is not None
        else settings.probe_fetch_sample_limit
    )
    cache_key = _doc_cache_key(
        start_url, scope, int(limit), int(fetch_total), max_pages, prefilter
    )
    cached = _doc_cache_get(cache_key, float(settings.probe_cache_ttl_hours or 0.0))
    if cached is not None:
        return cached
    effective_scope = dict(scope or {})
    follow = bool(
        effective_scope.get("follow_links", False) or settings.follow_links_default
    )
    async with build_async_client(settings) as client:
        robots = RobotsChecker(
            conn,
            client,
            ttl_days=settings.robots_cache_ttl_days,
            user_agent=settings.user_agent,
            max_retries=settings.fetch_max_retries,
            retry_base_seconds=settings.http_retry_base_seconds,
            retry_cap_seconds=settings.http_retry_cap_seconds,
        )
        seeder = UrlSeeder(
            client,
            robots,
            cache_ttl_hours=settings.probe_cache_ttl_hours,
            max_sitemap_depth=settings.sitemap_max_depth,
            seed_cache_cap=settings.seed_cache_cap,
            retry_base_seconds=settings.http_retry_base_seconds,
            retry_cap_seconds=settings.http_retry_cap_seconds,
        )
        prefixes = tuple(effective_scope.get("path_prefixes") or ())
        seed = await seeder.discover(
            start_url,
            prefilter=prefilter,
            max_pages=None,
            query=effective_scope.get("crawl_query"),
            score_threshold=effective_scope.get("score_threshold"),
            path_prefixes=prefixes or None,
        )
        accepted, rejected, truncated, _stats = plan_targets(
            seed, start_url, effective_scope, None
        )
        fetch_urls = list(accepted[: max(0, int(limit))])[: max(0, int(fetch_total))]
        if fetch_urls:
            details, code_stats = await _fetch_sample_heads(
                client,
                fetch_urls,
                timeout_s=float(settings.probe_fetch_timeout or 10.0),
            )
        else:
            details = []
            code_stats = []
    budget_exceeded = max_pages is not None and len(accepted) > max_pages
    language_distribution: dict[str, int] = {}
    for stat in code_stats:
        for lang, count in stat.languages.items():
            language_distribution[lang] = language_distribution.get(lang, 0) + int(
                count
            )
    usage_marked_pages = [stat.url for stat in code_stats if stat.usage_marked]
    total_blocks = sum(stat.blocks for stat in code_stats)
    if max_pages is not None and len(accepted) > max_pages:
        code_budget_hint = (
            f"over page budget: {len(accepted)} pages over budget {max_pages};"
            f" sampled {len(code_stats)} pages hold {total_blocks} code blocks"
        )
    elif total_blocks == 0 and code_stats:
        code_budget_hint = (
            f"no code blocks in {len(code_stats)} sampled pages;"
            " check scope or register a repository source instead"
        )
    else:
        code_budget_hint = (
            f"{total_blocks} code blocks across {len(code_stats)} sampled pages"
            if code_stats
            else ""
        )
    probe = DocProbe(
        start_url=start_url,
        source=seed.source,
        total_discovered=len(seed.urls),
        accepted=len(accepted),
        rejected=len(rejected),
        truncated=bool(truncated or seed.truncated),
        failed=bool(seed.failed),
        cross_site=len(seed.cross_site),
        max_pages=max_pages,
        budget_exceeded=bool(budget_exceeded),
        follow_links=follow,
        follow_expansion_unknown=follow,
        prefix_groups=_prefix_groups(accepted),
        samples=list(accepted[: max(0, int(limit))]),
        sample_details=details,
        errors=dict(seed.errors),
        code_stats=code_stats,
        language_distribution=dict(sorted(language_distribution.items())),
        usage_marked_pages=usage_marked_pages,
        code_budget_hint=code_budget_hint,
    )
    _doc_cache_put(cache_key, probe)
    return probe


def probe_docs(
    conn,
    settings,
    start_url: str,
    *,
    scope: dict[str, Any] | None = None,
    sample_limit: int | None = None,
    fetch_sample_limit: int | None = None,
    max_pages: int | None = None,
    prefilter: bool = False,
) -> DocProbe:
    import asyncio

    return asyncio.run(
        probe_docs_async(
            conn,
            settings,
            start_url,
            scope=scope,
            sample_limit=sample_limit,
            fetch_sample_limit=fetch_sample_limit,
            max_pages=max_pages,
            prefilter=prefilter,
        )
    )
