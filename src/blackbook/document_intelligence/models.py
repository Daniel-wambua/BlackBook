"""Canonical, parser-independent document representation.

A parser's only job is to turn one file into a :class:`CanonicalDocument`.
Everything downstream — quality checks, chunking, storage, MCP responses —
works on this model, so adding a parser never touches the index.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

TEXT_FORMATS = {"md", "markdown", "txt", "rst", "html", "htm"}
OFFICE_FORMATS = {"docx", "xlsx", "pptx"}
SUPPORTED_FORMATS = {"pdf", *TEXT_FORMATS, *OFFICE_FORMATS}


@dataclass
class Block:
    """One ordered unit of content, with its exact provenance."""

    text: str
    block_type: str = "text"  # text | heading | table | code | image | form_field
    page: int | None = None
    section_path: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Table:
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    page: int | None = None
    section_path: list[str] = field(default_factory=list)
    caption: str = ""

    def to_markdown(self) -> str:
        width = max([len(self.headers), *(len(r) for r in self.rows)], default=0)
        if width == 0:
            return ""
        headers = self.headers + [""] * (width - len(self.headers))
        lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * width]
        for row in self.rows:
            cells = list(row) + [""] * (width - len(row))
            lines.append("| " + " | ".join(cells) + " |")
        return "\n".join(lines)


@dataclass
class FormField:
    """An extracted form field. ``value=None`` means no value was present.

    There is deliberately no confidence score: parsers report what the file
    says, not how sure a model feels about it.
    """

    name: str
    field_type: str = "unknown"
    value: str | None = None
    options: list[str] = field(default_factory=list)
    page: int | None = None
    uncertain: bool = False


@dataclass
class Page:
    number: int
    text: str = ""
    blocks: list[Block] = field(default_factory=list)
    image_count: int = 0
    ocr_used: bool = False


@dataclass
class ExtractionStatistics:
    page_count: int = 0
    text_chars: int = 0
    empty_pages: int = 0
    heading_count: int = 0
    table_count: int = 0
    image_count: int = 0
    form_field_count: int = 0
    elapsed_seconds: float = 0.0


@dataclass
class CanonicalDocument:
    document_id: str  # sha256 of the file bytes
    source_path: str
    content_hash: str  # sha256 of normalized text (change detection)
    title: str
    format: str
    pages: list[Page] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    headings: list[str] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    forms: list[FormField] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    parser: str = ""
    parser_version: str = ""
    extraction_warnings: list[str] = field(default_factory=list)
    extraction_statistics: ExtractionStatistics = field(
        default_factory=ExtractionStatistics
    )
    # The parser's own text, before canonical normalization. Kept so the raw
    # extraction can be audited without re-running the parser.
    raw_text: str = ""

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text).strip()

    def finalize(self, elapsed_seconds: float = 0.0) -> "CanonicalDocument":
        """Derive headings/tables/blocks stats from the page blocks."""
        if not self.blocks:
            self.blocks = [b for p in self.pages for b in p.blocks]
        self.headings = [
            b.text for b in self.blocks if b.block_type == "heading" and b.text
        ]
        self.extraction_statistics = ExtractionStatistics(
            page_count=len(self.pages),
            text_chars=sum(len(p.text) for p in self.pages),
            empty_pages=sum(1 for p in self.pages if not p.text.strip()),
            heading_count=len(self.headings),
            table_count=len(self.tables),
            image_count=sum(p.image_count for p in self.pages),
            form_field_count=len(self.forms),
            elapsed_seconds=round(elapsed_seconds, 4),
        )
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CanonicalDocument":
        pages = [
            Page(
                number=p["number"],
                text=p.get("text", ""),
                blocks=[Block(**b) for b in p.get("blocks", [])],
                image_count=p.get("image_count", 0),
                ocr_used=p.get("ocr_used", False),
            )
            for p in data.get("pages", [])
        ]
        blocks = [Block(**b) for b in data.get("blocks", [])]
        tables = [Table(**t) for t in data.get("tables", [])]
        forms = [FormField(**f) for f in data.get("forms", [])]
        stats = ExtractionStatistics(**data.get("extraction_statistics", {}))
        return cls(
            document_id=data["document_id"],
            source_path=data["source_path"],
            content_hash=data["content_hash"],
            title=data.get("title", ""),
            format=data.get("format", ""),
            pages=pages,
            blocks=blocks,
            headings=data.get("headings", []),
            tables=tables,
            forms=forms,
            metadata=data.get("metadata", {}),
            parser=data.get("parser", ""),
            parser_version=data.get("parser_version", ""),
            extraction_warnings=data.get("extraction_warnings", []),
            extraction_statistics=stats,
            raw_text=data.get("raw_text", ""),
        )
