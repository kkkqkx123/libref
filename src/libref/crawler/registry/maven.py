"""Maven Central provider: coordinate normalization plus metadata and POM parsing.

The Maven-specific part of the registry subpackage; shared URL sanitization and
version logic live in the subpackage facade. Coordinates take the form
group:artifact, with case preserved to keep repository paths correct.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any

from libref.crawler.registry import is_repo_host_url, sanitize_http_url


def normalize_maven_name(name: str) -> str:
    """Coordinate normalization: trim whitespace; trim group and artifact separately; missing colon is a usage error."""
    text = name.strip()
    if ":" not in text:
        raise ValueError(f"maven name must look like group:artifact: {name!r}")
    group, _, artifact = text.partition(":")
    group = group.strip()
    artifact = artifact.strip()
    if not group or not artifact:
        raise ValueError(f"maven name must look like group:artifact: {name!r}")
    if "/" in group or "/" in artifact or " " in group or " " in artifact:
        raise ValueError(f"invalid maven coordinates: {name!r}")
    if artifact.count(":") or group.count(":"):
        raise ValueError(f"invalid maven coordinates: {name!r}")
    return f"{group}:{artifact}"


def split_maven_name(name: str) -> tuple[str, str]:
    group, _, artifact = normalize_maven_name(name).partition(":")
    return group, artifact


MAVEN_SEARCH_URL = "https://search.maven.org/solrsearch/select"


def maven_search_url(query: str, rows: int, base: str = MAVEN_SEARCH_URL) -> str:
    from urllib.parse import urlencode

    return f"{base.rstrip('/')}?{urlencode({'q': query.strip(), 'rows': max(1, rows), 'wt': 'json'})}"


def maven_search_url_for(settings, query: str, rows: int) -> str:
    """Search address from settings so an explicit search base applies; falls back to the built-in Solr endpoint."""
    from libref.crawler.registry import registry_search_base_for

    return maven_search_url(
        query, rows, base=registry_search_base_for("maven", settings, MAVEN_SEARCH_URL)
    )


def parse_maven_search(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten Solr docs into ranking inputs; native order carries relevance."""
    out: list[dict[str, Any]] = []
    response = payload.get("response") or {}
    for position, doc in enumerate(response.get("docs") or []):
        group = str(doc.get("g") or "").strip()
        artifact = str(doc.get("a") or "").strip()
        if not group or not artifact:
            continue
        out.append(
            {
                "name": f"{group}:{artifact}",
                "version": str(doc.get("latestVersion") or ""),
                "description": "",
                "homepage": None,
                "repo_url": None,
                "popularity": doc.get("versionCount", 0),
                "updated": doc.get("timestamp"),
                "position": position,
            }
        )
    return out


def maven_metadata_url(base: str, group: str, artifact: str) -> str:
    path = group.replace(".", "/")
    return f"{base.rstrip('/')}/{path}/{artifact}/maven-metadata.xml"


def maven_pom_url(base: str, group: str, artifact: str, version: str) -> str:
    path = group.replace(".", "/")
    return f"{base.rstrip('/')}/{path}/{artifact}/{version}/{artifact}-{version}.pom"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _first_text(root: ET.Element, names: tuple[str, ...]) -> str | None:
    for node in root.iter():
        if _local(node.tag) in names and node.text and node.text.strip():
            return node.text.strip()
    return None


def parse_maven_metadata(xml_text: str) -> tuple[str | None, list[str]]:
    """Parse the version list and stable version; return empty when versioning is missing."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None, []
    versioning: ET.Element | None = None
    for node in root.iter():
        if _local(node.tag) == "versioning":
            versioning = node
            break
    scope = versioning if versioning is not None else root
    versions: list[str] = []
    if versioning is not None:
        versions_node: ET.Element | None = None
        for child in list(versioning):
            if _local(child.tag) == "versions":
                versions_node = child
                break
        for node in list(versions_node) if versions_node is not None else []:
            if _local(node.tag) == "version" and node.text and node.text.strip():
                versions.append(node.text.strip())
    else:
        for node in root.iter():
            if _local(node.tag) == "version" and node.text and node.text.strip():
                # Degenerate metadata without a versioning wrapper; keep the old
                # whole-document collection so resolution still yields something.
                versions.append(node.text.strip())
    # Deduplicate, preserving order
    seen: set[str] = set()
    ordered: list[str] = []
    for v in versions:
        if v not in seen:
            seen.add(v)
            ordered.append(v)
    stable: str | None = None
    for key in ("release", "latest"):
        text = _first_text(scope, (key,))
        if text:
            stable = text
            break
    return stable, ordered


def _clean_scm_url(raw: str | None) -> str | None:
    if not raw:
        return None
    text = raw.strip().strip("<>\"'")
    if text.startswith("scm:"):
        # scm:git:https://... — take the last recognizable protocol segment
        idx = text.find("https://")
        jdx = text.find("http://")
        if idx >= 0:
            text = text[idx:]
        elif jdx >= 0:
            text = text[jdx:]
        else:
            text = text.split(":")[-1]
    return text or None


def rank_maven_candidates(
    project_url: str | None,
    *,
    allow_private: bool = False,
) -> list[str]:
    out: list[str] = []
    clean = sanitize_http_url(project_url, allow_private=allow_private)
    if clean and not is_repo_host_url(clean):
        out.append(clean)
    return out


def parse_maven_pom(
    xml_text: str, *, allow_private: bool = False
) -> tuple[str | None, list[str], str | None]:
    """Parse the project URL and repo URL; the repo URL is a hint only and never a candidate."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None, [], None
    project_url: str | None = None
    for child in list(root):
        # Project URL is a direct child of the project root; nested urls under
        # licenses, developers, or scm must not win over it.
        if _local(child.tag) == "url" and child.text and child.text.strip():
            project_url = child.text.strip()
            break
    if project_url is None:
        for node in root.iter():
            if _local(node.tag) == "url" and node.text and node.text.strip():
                project_url = node.text.strip()
                break
    scm_url: str | None = None
    for child in list(root):
        if _local(child.tag) != "scm":
            continue
        for node in child.iter():
            if _local(node.tag) == "url" and node.text and node.text.strip():
                scm_url = _clean_scm_url(node.text)
                break
        break
    if scm_url is None:
        for node in root.iter():
            if _local(node.tag) != "scm":
                continue
            for child in list(node):
                if _local(child.tag) == "url" and child.text and child.text.strip():
                    scm_url = _clean_scm_url(child.text)
                    break
            break
    homepage = sanitize_http_url(project_url, allow_private=allow_private)
    candidates = rank_maven_candidates(project_url, allow_private=allow_private)
    repo_url = sanitize_http_url(_clean_scm_url(scm_url), allow_private=allow_private)
    return homepage, candidates, repo_url
