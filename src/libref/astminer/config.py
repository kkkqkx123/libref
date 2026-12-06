"""Declarative language config: adding a language only requires a query module and registration."""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
from collections.abc import Callable
from dataclasses import dataclass

from libref.astminer import queries as _queries


@dataclass(frozen=True)
class LanguageConfig:
    name: str
    grammar: str
    file_suffixes: tuple[str, ...]
    config_version: int = 1
    language_fn: str = "language"


C_CONFIG = LanguageConfig(
    name="c",
    grammar="tree_sitter_c",
    file_suffixes=(".c",),
    config_version=1,
)

# Header suffixes are routed to C++: a C++ header parsed as C loses classes and
# members, while the C++ grammar still covers the C constructs used in headers.
CPP_CONFIG = LanguageConfig(
    name="cpp",
    grammar="tree_sitter_cpp",
    file_suffixes=(".cc", ".cpp", ".cxx", ".hpp", ".hh", ".h"),
    config_version=1,
)

PYTHON_CONFIG = LanguageConfig(
    name="python",
    grammar="tree_sitter_python",
    file_suffixes=(".py", ".pyi"),
    config_version=1,
)

JAVA_CONFIG = LanguageConfig(
    name="java",
    grammar="tree_sitter_java",
    file_suffixes=(".java",),
    config_version=1,
)

JAVASCRIPT_CONFIG = LanguageConfig(
    name="javascript",
    grammar="tree_sitter_javascript",
    file_suffixes=(".js", ".mjs", ".cjs", ".jsx"),
    config_version=1,
)

RUST_CONFIG = LanguageConfig(
    name="rust",
    grammar="tree_sitter_rust",
    file_suffixes=(".rs",),
    config_version=1,
)

GO_CONFIG = LanguageConfig(
    name="go",
    grammar="tree_sitter_go",
    file_suffixes=(".go",),
    config_version=1,
)

CSHARP_CONFIG = LanguageConfig(
    name="csharp",
    grammar="tree_sitter_c_sharp",
    file_suffixes=(".cs",),
    config_version=1,
)

KOTLIN_CONFIG = LanguageConfig(
    name="kotlin",
    grammar="tree_sitter_kotlin",
    file_suffixes=(".kt", ".kts"),
    config_version=1,
)

GROOVY_CONFIG = LanguageConfig(
    name="groovy",
    grammar="tree_sitter_groovy",
    file_suffixes=(".groovy", ".gradle"),
    config_version=1,
)

TYPESCRIPT_CONFIG = LanguageConfig(
    name="typescript",
    grammar="tree_sitter_typescript",
    file_suffixes=(".ts", ".mts", ".cts", ".tsx"),
    config_version=1,
    language_fn="language_tsx",
)

LANGUAGE_CONFIGS: dict[str, LanguageConfig] = {
    "c": C_CONFIG,
    "cpp": CPP_CONFIG,
    "python": PYTHON_CONFIG,
    "java": JAVA_CONFIG,
    "javascript": JAVASCRIPT_CONFIG,
    "typescript": TYPESCRIPT_CONFIG,
    "rust": RUST_CONFIG,
    "go": GO_CONFIG,
    "csharp": CSHARP_CONFIG,
    "kotlin": KOTLIN_CONFIG,
    "groovy": GROOVY_CONFIG,
}


def config_for_suffix(suffix: str) -> LanguageConfig | None:
    for cfg in LANGUAGE_CONFIGS.values():
        if suffix in cfg.file_suffixes:
            return cfg
    return None


def all_suffixes() -> tuple[str, ...]:
    seen: list[str] = []
    for cfg in LANGUAGE_CONFIGS.values():
        for suffix in cfg.file_suffixes:
            if suffix not in seen:
                seen.append(suffix)
    return tuple(seen)


def grammar_fingerprint(cfg: LanguageConfig) -> str:
    import tree_sitter

    runtime = getattr(tree_sitter, "__version__", "unknown")
    try:
        wheel = importlib.metadata.version(cfg.grammar)
    except importlib.metadata.PackageNotFoundError:
        wheel = "unknown"
    blob = "\x00".join(
        [
            runtime,
            wheel,
            cfg.grammar,
            getattr(cfg, "language_fn", "language"),
            cfg.name,
            str(cfg.config_version),
            _queries.fingerprint_fragment(cfg.name),
            ",".join(cfg.file_suffixes),
            _rules_fingerprint(),
        ]
    )
    return hashlib.sha1(blob.encode()).hexdigest()


_rules_digest: str | None = None


def _rules_fingerprint() -> str:
    """Digest of extraction rule text; logic edits invalidate cached parses."""
    global _rules_digest
    if _rules_digest is not None:
        return _rules_digest
    from pathlib import Path

    base = Path(__file__).resolve().parent
    parts: list[str] = []
    for rel in (
        "engine.py",
        "c_shadow.py",
        "context.py",
        "rules/entities.py",
        "rules/aliases.py",
        "rules/text.py",
    ):
        try:
            parts.append((base / rel).read_text(encoding="utf-8"))
        except OSError:
            parts.append("")
    _rules_digest = hashlib.sha1("\x00".join(parts).encode()).hexdigest()
    return _rules_digest


def load_language(cfg: LanguageConfig):
    from tree_sitter import Language

    mod = importlib.import_module(cfg.grammar)
    factory: Callable[[], object] = getattr(mod, cfg.language_fn)
    return Language(factory())


def check_config(cfg: LanguageConfig) -> None:
    if not cfg.file_suffixes or not all(s.startswith(".") for s in cfg.file_suffixes):
        raise ValueError(f"bad suffixes for {cfg.name}")
    language = load_language(cfg)
    from tree_sitter import Query

    for kind in _queries.KINDS:
        Query(language, _queries.get(cfg.name, kind))
    _queries.validate_captures(cfg.name)
