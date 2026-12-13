"""Optional Docling adapter.

Docling is the structure-aware primary parser for complex documents when it is
installed. It is imported lazily so a normal BlackBook install never pays its
start-up cost, and it is never required: PyMuPDF remains the PDF baseline.
"""

from __future__ import annotations

import importlib.util
import time
from pathlib import Path

from blackbook.document_intelligence.models import (
    Block,
    CanonicalDocument,
    Page,
    Table,
)
from blackbook.document_intelligence.parsers.base import ParserError
from blackbook.document_intelligence.safety import sha256_file
from blackbook.ingestion.base import content_hash


def available() -> bool:
    return importlib.util.find_spec("docling") is not None


def version() -> str:
    try:
        from importlib.metadata import version as dist_version

        return dist_version("docling")
    except Exception:
        return "unknown"


class DoclingParser:
    name = "docling"
    version = "optional"

    def parse(self, path: str, fmt: str, *, deep: bool = False) -> CanonicalDocument:
        if not available():
            raise ParserError(
                "Docling is not installed; run: "
                "pip install 'blackbook-mcp[documents]'"
            )
        started = time.perf_counter()
        try:
            from docling.document_converter import DocumentConverter
        except ImportError as exc:
            raise ParserError(f"Docling could not be imported: {exc}") from exc

        try:
            result = DocumentConverter().convert(str(path))
            document = result.document
        except Exception as exc:
            raise ParserError(f"Docling failed to convert the document: {exc}") from exc

        warnings: list[str] = []
        blocks: list[Block] = []
        tables: list[Table] = []
        sections: list[str] = []

        try:
            page_numbers = sorted(int(p) for p in document.pages)
        except Exception:
            page_numbers = [1]

        for item in getattr(document, "texts", []):
            try:
                text = (item.text or "").strip()
                if not text:
                    continue
                page = _page_of(item)
                label = str(getattr(item, "label", "") or "")
                if label in {"section_header", "title"}:
                    level = int(getattr(item, "level", 1) or 1)
                    sections = sections[: max(0, level - 1)] + [text]
                    blocks.append(Block(text=text, block_type="heading", page=page,
                                        section_path=list(sections)))
                else:
                    blocks.append(Block(text=text, page=page,
                                        section_path=list(sections),
                                        metadata={"label": label}))
            except Exception as exc:
                warnings.append(f"Docling text item skipped: {exc}")

        for item in getattr(document, "tables", []):
            try:
                page = _page_of(item)
                table = _docling_table(item, page, sections, warnings)
                if table:
                    tables.append(table)
                    blocks.append(Block(text=table.to_markdown(), block_type="table",
                                        page=page, section_path=list(sections)))
            except Exception as exc:
                warnings.append(f"Docling table skipped: {exc}")

        images: dict[int, int] = {}
        for item in getattr(document, "pictures", []):
            page = _page_of(item) or 1
            images[page] = images.get(page, 0) + 1

        raw_text = ""
        try:
            raw_text = document.export_to_markdown()
        except Exception as exc:
            warnings.append(f"Docling markdown export failed: {exc}")
            raw_text = "\n\n".join(b.text for b in blocks)

        if not raw_text.strip():
            raise ParserError("Docling produced no text")

        by_page: dict[int, list[Block]] = {}
        for block in blocks:
            by_page.setdefault(block.page or 1, []).append(block)
        pages = [
            Page(
                number=number,
                text="\n\n".join(b.text for b in by_page.get(number, [])),
                blocks=by_page.get(number, []),
                image_count=images.get(number, 0),
            )
            for number in page_numbers
        ]
        if not pages:
            pages = [Page(number=1, text=raw_text, blocks=blocks)]

        doc = CanonicalDocument(
            document_id=sha256_file(Path(path)),
            source_path=str(path),
            content_hash=content_hash(raw_text),
            title=_title(document, Path(path)),
            format=fmt,
            pages=pages,
            blocks=blocks,
            tables=tables,
            forms=[],  # Docling does not expose AcroForm values.
            metadata={"parser_backend": "docling"},
            parser=self.name,
            parser_version=version(),
            extraction_warnings=warnings,
            raw_text=raw_text,
        )
        doc.finalize(time.perf_counter() - started)
        return doc


def _page_of(item) -> int | None:
    try:
        prov = getattr(item, "prov", None) or []
        if prov:
            return int(prov[0].page_no)
    except Exception:
        pass
    return None


def _docling_table(item, page, sections, warnings) -> Table | None:
    try:
        frame = item.export_to_dataframe()
        rows = [
            ["" if value is None else str(value) for value in row]
            for row in frame.values.tolist()
        ]
        headers = [str(c) for c in frame.columns]
    except Exception:
        try:
            text = item.export_to_markdown()
        except Exception:
            return None
        return Table(headers=[], rows=[[line] for line in text.splitlines() if line],
                     page=page, section_path=list(sections))
    rows = [r for r in rows if any(r)]
    if not rows:
        return None
    return Table(headers=headers, rows=rows, page=page,
                 section_path=list(sections))


def _title(document, path: Path) -> str:
    for attr in ("title", "name"):
        try:
            value = getattr(document, attr, None)
            if value and str(value).strip():
                return str(value).strip()
        except Exception:
            pass
    return path.stem

