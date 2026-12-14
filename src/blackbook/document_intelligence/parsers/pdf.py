"""PDF parsing: PyMuPDF for structure, pypdf for interactive forms.

PyMuPDF is the primary extractor because BlackBook already depends on it and
it preserves per-page text, fonts and table geometry. pypdf is used only for
AcroForm field metadata, which it exposes more directly.
"""

from __future__ import annotations

import time
from pathlib import Path

import pymupdf

from blackbook.document_intelligence.models import (
    Block,
    CanonicalDocument,
    FormField,
    Page,
    Table,
)
from blackbook.document_intelligence.parsers.base import ParserError
from blackbook.document_intelligence.safety import sha256_file
from blackbook.ingestion.base import content_hash
from blackbook.ingestion.pdf_structure import analyze_page


_FIELD_TYPES = {"/Tx": "text", "/Btn": "button", "/Ch": "choice", "/Sig": "signature"}


class PDFParser:
    name = "pymupdf"
    version = pymupdf.__version__

    def parse(self, path: str, fmt: str, *, deep: bool = False) -> CanonicalDocument:
        started = time.perf_counter()
        file_path = Path(path)
        warnings: list[str] = []
        try:
            reader = pymupdf.open(str(file_path))
        except Exception as exc:  # corrupt/encrypted file
            raise ParserError(f"cannot open PDF: {exc}") from exc

        try:
            if reader.needs_pass:
                # Many "encrypted" PDFs only set an owner password; an empty
                # user password opens them. If that fails, say so explicitly
                # instead of letting a later page call raise a vague error.
                if not reader.authenticate(""):
                    raise ParserError(
                        "PDF is encrypted and requires a password; decrypt it "
                        "before ingestion"
                    )
                warnings.append(
                    "PDF was encrypted with an empty user password; opened for extraction"
                )
            # pypdf costs ~150 ms per file; only load it when the PDF actually
            # has AcroForm widgets.
            has_forms = bool(getattr(reader, "is_form_pdf", 0))
            meta = reader.metadata or {}
            title = str(meta.get("title") or "").strip() or file_path.stem

            pages: list[Page] = []
            tables: list[Table] = []
            blocks: list[Block] = []
            sections: list[str] = []
            for number, page in enumerate(reader, start=1):
                content = analyze_page(page, number)
                image_count = len(page.get_images(full=True))
                ocr_used = False
                # Deep mode is the only place OCR runs. PyMuPDF drives the
                # system Tesseract binary; when it is absent we say so rather
                # than indexing an empty page.
                if deep and not content.text.strip() and image_count:
                    try:
                        textpage = page.get_textpage_ocr()
                        ocr_text = page.get_text("text", textpage=textpage)
                    except Exception as exc:
                        warnings.append(
                            f"OCR unavailable on page {number} "
                            f"(install tesseract): {exc}"
                        )
                    else:
                        if ocr_text.strip():
                            content.text = ocr_text
                            ocr_used = True
                        else:
                            warnings.append(
                                f"OCR produced no text on page {number}"
                            )
                page_blocks: list[Block] = []
                for heading in content.headings:
                    heading = " ".join(heading.split())
                    if not heading:
                        continue
                    sections = [heading]
                    block = Block(
                        text=heading,
                        block_type="heading",
                        page=number,
                        section_path=list(sections),
                    )
                    page_blocks.append(block)
                    blocks.append(block)

                for para in _paragraphs(content.text):
                    block = Block(
                        text=para,
                        block_type="text",
                        page=number,
                        section_path=list(sections),
                    )
                    page_blocks.append(block)
                    blocks.append(block)

                for code in content.code_blocks:
                    block = Block(
                        text=code,
                        block_type="code",
                        page=number,
                        section_path=list(sections),
                    )
                    page_blocks.append(block)
                    blocks.append(block)

                for table in _pdf_tables(page, number, sections, warnings):
                    tables.append(table)
                    block = Block(
                        text=table.to_markdown(),
                        block_type="table",
                        page=number,
                        section_path=list(sections),
                        metadata={"headers": table.headers, "rows": len(table.rows)},
                    )
                    page_blocks.append(block)
                    blocks.append(block)

                pages.append(
                    Page(
                        number=number,
                        text=content.text,
                        blocks=page_blocks,
                        image_count=image_count,
                        ocr_used=ocr_used,
                    )
                )
        finally:
            reader.close()

        forms = _form_fields(file_path, warnings) if has_forms else []
        raw_text = "\n\n".join(p.text for p in pages)
        doc = CanonicalDocument(
            document_id=sha256_file(file_path),
            source_path=str(file_path),
            content_hash=content_hash(raw_text),
            title=title,
            format="pdf",
            pages=pages,
            blocks=blocks,
            tables=tables,
            forms=forms,
            metadata={
                "author": meta.get("author"),
                "subject": meta.get("subject"),
                "page_count": len(pages),
                "title_inferred": not bool(str(meta.get("title") or "").strip()),
            },
            parser=self.name,
            parser_version=self.version,
            extraction_warnings=warnings,
            raw_text=raw_text,
        )
        doc.finalize(time.perf_counter() - started)

        if doc.extraction_statistics.text_chars == 0:
            doc.extraction_warnings.append(
                "no extractable text (scanned/image-only PDF?); OCR is required "
                "before this document can be indexed"
            )
        return doc


def _paragraphs(text: str) -> list[str]:
    import re

    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def _pdf_tables(
    page: pymupdf.Page,
    number: int,
    sections: list[str],
    warnings: list[str],
) -> list[Table]:
    try:
        # find_tables() is the single most expensive call in extraction. A
        # table with no drawn grid needs a layout model, which is Docling's
        # job; in lightweight mode skip pages that cannot have a ruled table.
        if len(page.get_drawings()) < 2:
            return []
        finder = page.find_tables()
    except Exception as exc:  # older pymupdf or a malformed page
        warnings.append(f"table detection failed on page {number}: {exc}")
        return []
    tables: list[Table] = []
    for found in getattr(finder, "tables", []):
        try:
            data = [[str(cell or "").strip() for cell in row] for row in found.extract()]
        except Exception as exc:
            warnings.append(f"table extraction failed on page {number}: {exc}")
            continue
        data = [row for row in data if any(row)]
        if not data:
            continue
        tables.append(
            Table(
                headers=data[0],
                rows=data[1:],
                page=number,
                section_path=list(sections),
            )
        )
    return tables


def _form_fields(path: Path, warnings: list[str]) -> list[FormField]:
    try:
        from pypdf import PdfReader
    except ImportError:  # pypdf is declared, but MCP must not fail if absent
        warnings.append("pypdf is not installed; interactive form fields were not read")
        return []
    try:
        reader = PdfReader(str(path), strict=False)
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                warnings.append("encrypted PDF; form fields could not be read")
                return []
        fields = reader.get_fields() or {}
    except Exception as exc:
        warnings.append(f"form field extraction failed: {exc}")
        return []

    parsed: list[FormField] = []
    for name, field in fields.items():
        try:
            ftype = _FIELD_TYPES.get(str(field.get("/FT", "")), "unknown")
            raw_value = field.get("/V")
            value = None if raw_value is None else str(raw_value)
            options = field.get("/Opt") or []
            if isinstance(options, (str, bytes)):
                options = [options]
            parsed.append(
                FormField(
                    name=str(name),
                    field_type=ftype,
                    value=value,
                    options=[str(o) for o in options],
                    # Absence is reported as absence; it is not a confidence.
                    uncertain=value is None,
                )
            )
        except Exception as exc:
            warnings.append(f"form field {name!r} could not be read: {exc}")
    return parsed
