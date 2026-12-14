"""Parser selection, controlled fallback, and file-level parsing."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from blackbook.document_intelligence import safety
from blackbook.document_intelligence.models import (
    OFFICE_FORMATS,
    SUPPORTED_FORMATS,
    CanonicalDocument,
)
from blackbook.document_intelligence.parsers import docling as docling_parser
from blackbook.document_intelligence.parsers.base import DocumentParser, ParserError
from blackbook.document_intelligence.parsers.html import HTMLParser
from blackbook.document_intelligence.parsers.office import OfficeParser
from blackbook.document_intelligence.parsers.pdf import PDFParser
from blackbook.document_intelligence.parsers.text import TextParser

log = logging.getLogger(__name__)

_PARSERS: dict[str, DocumentParser] = {
    "pymupdf": PDFParser(),
    "docling": docling_parser.DoclingParser(),
    "office": OfficeParser(),
    "beautifulsoup": HTMLParser(),
    "text": TextParser(),
}


def parser_for(fmt: str, *, mode: str = "lightweight", name: str = "") -> DocumentParser:
    """Choose a parser for a format, honoring an explicit override."""
    if name:
        parser = _PARSERS.get(name)
        if parser is None:
            raise ParserError(
                f"unknown parser {name!r}; choose one of {sorted(_PARSERS)}"
            )
        return parser

    if fmt == "pdf":
        if mode == "deep" and docling_parser.available():
            return _PARSERS["docling"]
        return _PARSERS["pymupdf"]
    if fmt in OFFICE_FORMATS:
        return _PARSERS["office"]
    if fmt in {"html", "htm"}:
        return _PARSERS["beautifulsoup"]
    if fmt in {"md", "markdown", "txt", "rst"}:
        return _PARSERS["text"]
    if docling_parser.available():
        return _PARSERS["docling"]
    raise ParserError(
        f"unsupported document format .{fmt}; install Docling for extra formats: "
        "pip install 'blackbook-mcp[documents]'"
    )


@dataclass
class ParseOutcome:
    document: CanonicalDocument
    fallback_used: bool = False


def parse_file(
    path: str | Path,
    roots: list[str | Path],
    *,
    max_bytes: int,
    mode: str = "lightweight",
    parser: str = "",
) -> ParseOutcome:
    """Validate and parse one file. Raises DocumentRejected/ParserError."""
    resolved = safety.validate_file(path, roots, max_bytes=max_bytes)
    fmt = safety.detect_format(resolved)
    if fmt not in SUPPORTED_FORMATS and not docling_parser.available():
        raise ParserError(f"unsupported document format: .{fmt}")

    selected = parser_for(fmt, mode=mode, name=parser)
    try:
        doc = selected.parse(str(resolved), fmt, deep=mode == "deep")
        doc.metadata.setdefault("parser_selected", selected.name)
        return ParseOutcome(document=doc)
    except ParserError:
        raise
    except Exception as exc:
        raise ParserError(f"{selected.name} failed: {exc}") from exc


def parse_with_fallback(
    path: str | Path,
    roots: list[str | Path],
    *,
    max_bytes: int,
    mode: str = "lightweight",
    parser: str = "",
) -> ParseOutcome:
    """Try the selected parser, then the format's baseline parser once.

    The failure is retained as an extraction warning so the result never hides
    that the preferred parser did not produce it.
    """
    try:
        return parse_file(
            path, roots, max_bytes=max_bytes, mode=mode, parser=parser
        )
    except Exception as first:
        fmt = safety.detect_format(Path(path))
        fallback = {
            "pdf": "pymupdf",
            "html": "beautifulsoup",
            "htm": "beautifulsoup",
            "docx": "office",
            "xlsx": "office",
            "pptx": "office",
            "md": "text",
            "markdown": "text",
            "txt": "text",
            "rst": "text",
        }.get(fmt)
        if not fallback or (parser and parser == fallback):
            raise
        log.warning("parser fallback for %s after failure: %s", path, first)
        outcome = parse_file(
            path, roots, max_bytes=max_bytes, mode=mode, parser=fallback
        )
        outcome.fallback_used = True
        outcome.document.extraction_warnings.insert(
            0, f"preferred parser failed ({first}); used {fallback}"
        )
        return outcome


def inspect_path(
    path: str | Path, roots: list[str | Path], *, max_bytes: int
) -> dict:
    """Return file/parser facts without parsing the document body."""
    resolved = safety.validate_file(path, roots, max_bytes=max_bytes)
    fmt = safety.detect_format(resolved)
    try:
        parser = parser_for(fmt)
        parser_name = parser.name
    except ParserError:
        parser_name = ""
    return {
        "path": str(resolved),
        "format": fmt,
        "size_bytes": resolved.stat().st_size,
        "document_id": safety.sha256_file(resolved),
        "parser": parser_name,
        "supported": fmt in SUPPORTED_FORMATS or docling_parser.available(),
        "docling_available": docling_parser.available(),
    }
