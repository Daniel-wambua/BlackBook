"""Office document parsing (DOCX, XLSX, PPTX).

The libraries are optional: importing this module never imports them, and a
missing library produces a clear install hint instead of an MCP start-up crash.
Office formats carry no reliable page numbers, so every block is anchored to a
logical page (document, sheet or slide) and the limitation is recorded.
"""

from __future__ import annotations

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

_INSTALL = "pip install 'blackbook-mcp[documents-office]'"


class OfficeParser:
    name = "office"
    version = "1"

    def parse(self, path: str, fmt: str, *, deep: bool = False) -> CanonicalDocument:
        started = time.perf_counter()
        if fmt == "docx":
            doc = self._docx(Path(path))
        elif fmt == "xlsx":
            doc = self._xlsx(Path(path))
        elif fmt == "pptx":
            doc = self._pptx(Path(path))
        else:
            raise ParserError(f"unsupported office format: {fmt}")
        doc.finalize(time.perf_counter() - started)
        return doc

    # -- DOCX --------------------------------------------------------------

    def _docx(self, path: Path) -> CanonicalDocument:
        try:
            from docx import Document as DocxDocument
        except ImportError as exc:
            raise ParserError(f"python-docx is not installed; run: {_INSTALL}") from exc

        document = DocxDocument(str(path))
        blocks: list[Block] = []
        sections: list[str] = []
        text_parts: list[str] = []
        for para in document.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            style = (para.style.name if para.style else "") or ""
            if style.lower().startswith(("heading", "title")):
                level = _heading_level(style)
                sections = sections[: max(0, level - 1)] + [text]
                blocks.append(
                    Block(text=text, block_type="heading", page=1,
                          section_path=list(sections), metadata={"style": style})
                )
            else:
                blocks.append(Block(text=text, page=1, section_path=list(sections)))
            text_parts.append(text)

        tables: list[Table] = []
        for table in document.tables:
            rows = [
                [cell.text.strip() for cell in row.cells] for row in table.rows
            ]
            rows = [r for r in rows if any(r)]
            if not rows:
                continue
            item = Table(headers=rows[0], rows=rows[1:], page=1,
                         section_path=list(sections))
            tables.append(item)
            blocks.append(
                Block(text=item.to_markdown(), block_type="table", page=1,
                      section_path=list(sections))
            )
            text_parts.append(item.to_markdown())

        forms = _docx_content_controls(document)
        title = _docx_title(document, path)
        warnings = ["page numbers are unavailable for DOCX; citations use page 1"]
        if forms:
            blocks.extend(
                Block(text=f"{f.name}: {f.value or ''}".strip(), block_type="form_field",
                      page=1, metadata={"field_type": f.field_type})
                for f in forms
            )
        raw_text = "\n\n".join(text_parts)
        pages = [Page(number=1, text=raw_text, blocks=blocks)]
        return CanonicalDocument(
            document_id=sha256_file(path),
            source_path=str(path),
            content_hash=content_hash(raw_text),
            title=title,
            format="docx",
            pages=pages,
            blocks=blocks,
            tables=tables,
            forms=forms,
            metadata={"page_numbers": False},
            parser=self.name,
            parser_version="python-docx",
            extraction_warnings=warnings,
            raw_text=raw_text,
        )

    # -- XLSX --------------------------------------------------------------

    def _xlsx(self, path: Path) -> CanonicalDocument:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise ParserError(f"openpyxl is not installed; run: {_INSTALL}") from exc

        workbook = load_workbook(str(path), read_only=True, data_only=True)
        pages: list[Page] = []
        blocks: list[Block] = []
        tables: list[Table] = []
        warnings: list[str] = []
        try:
            for number, sheet in enumerate(workbook.worksheets, start=1):
                rows = [
                    ["" if cell is None else str(cell).strip() for cell in row]
                    for row in sheet.iter_rows(values_only=True)
                ]
                rows = [r for r in rows if any(r)]
                text = "\n".join("\t".join(r) for r in rows)
                page_blocks: list[Block] = [
                    Block(text=sheet.title, block_type="heading", page=number,
                          section_path=[sheet.title])
                ]
                if rows:
                    table = Table(headers=rows[0], rows=rows[1:], page=number,
                                  section_path=[sheet.title], caption=sheet.title)
                    tables.append(table)
                    page_blocks.append(
                        Block(text=table.to_markdown(), block_type="table",
                              page=number, section_path=[sheet.title])
                    )
                pages.append(Page(number=number, text=text, blocks=page_blocks))
                blocks.extend(page_blocks)
        finally:
            workbook.close()

        title = path.stem
        warnings.append("sheet names are used as page anchors; XLSX has no printed pages")
        raw_text = "\n\n".join(p.text for p in pages)
        return CanonicalDocument(
            document_id=sha256_file(path),
            source_path=str(path),
            content_hash=content_hash(raw_text),
            title=title,
            format="xlsx",
            pages=pages,
            blocks=blocks,
            tables=tables,
            metadata={"page_numbers": False, "sheets": [p.number for p in pages]},
            parser=self.name,
            parser_version="openpyxl",
            extraction_warnings=warnings,
            raw_text=raw_text,
        )

    # -- PPTX --------------------------------------------------------------

    def _pptx(self, path: Path) -> CanonicalDocument:
        try:
            from pptx import Presentation
        except ImportError as exc:
            raise ParserError(f"python-pptx is not installed; run: {_INSTALL}") from exc

        presentation = Presentation(str(path))
        pages: list[Page] = []
        blocks: list[Block] = []
        tables: list[Table] = []
        for number, slide in enumerate(presentation.slides, start=1):
            sections: list[str] = []
            page_blocks: list[Block] = []
            page_text: list[str] = []
            title_shape = slide.shapes.title
            title_id = title_shape.shape_id if title_shape is not None else None
            for shape in slide.shapes:
                if getattr(shape, "has_table", False):
                    rows = [
                        [cell.text.strip() for cell in row.cells]
                        for row in shape.table.rows
                    ]
                    rows = [r for r in rows if any(r)]
                    if rows:
                        table = Table(headers=rows[0], rows=rows[1:], page=number,
                                      section_path=list(sections))
                        tables.append(table)
                        page_blocks.append(
                            Block(text=table.to_markdown(), block_type="table",
                                  page=number, section_path=list(sections))
                        )
                        page_text.append(table.to_markdown())
                    continue
                if not getattr(shape, "has_text_frame", False):
                    continue
                text = shape.text_frame.text.strip()
                if not text:
                    continue
                if title_id is not None and shape.shape_id == title_id:
                    sections = [text]
                    page_blocks.append(
                        Block(text=text, block_type="heading", page=number,
                              section_path=list(sections))
                    )
                else:
                    page_blocks.append(
                        Block(text=text, page=number, section_path=list(sections))
                    )
                page_text.append(text)
            pages.append(
                Page(number=number, text="\n\n".join(page_text), blocks=page_blocks)
            )
            blocks.extend(page_blocks)

        title = path.stem
        raw_text = "\n\n".join(p.text for p in pages)
        return CanonicalDocument(
            document_id=sha256_file(path),
            source_path=str(path),
            content_hash=content_hash(raw_text),
            title=title,
            format="pptx",
            pages=pages,
            blocks=blocks,
            tables=tables,
            metadata={"page_numbers": True, "slides": len(pages)},
            parser=self.name,
            parser_version="python-pptx",
            extraction_warnings=["slide numbers are used as page anchors"],
            raw_text=raw_text,
        )


def _heading_level(style: str) -> int:
    digits = "".join(ch for ch in style if ch.isdigit())
    try:
        return max(1, min(6, int(digits))) if digits else 1
    except ValueError:
        return 1


def _docx_title(document, path: Path) -> str:
    try:
        title = (document.core_properties.title or "").strip()
    except Exception:
        title = ""
    return title or path.stem


def _docx_content_controls(document) -> list:
    """Extract Word content-control fields (w:sdt), value or absent."""
    try:
        from docx.oxml.ns import qn
    except ImportError:
        return []
    from blackbook.document_intelligence.models import FormField

    fields = []
    try:
        for sdt in document.element.body.iter(qn("w:sdt")):
            alias = sdt.find(".//" + qn("w:alias"))
            tag = sdt.find(".//" + qn("w:tag"))
            name = (alias.get(qn("w:val")) if alias is not None else None) or (
                tag.get(qn("w:val")) if tag is not None else None
            )
            if not name:
                continue
            texts = [t.text for t in sdt.iter(qn("w:t")) if t.text]
            value = "".join(texts).strip() or None
            fields.append(
                FormField(
                    name=str(name),
                    field_type="content_control",
                    value=value,
                    uncertain=value is None,
                )
            )
    except Exception:
        return fields
    return fields
