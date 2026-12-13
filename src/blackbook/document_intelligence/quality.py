"""Extraction quality checks.

Quality is a gate, not a score: obviously broken output is not indexed. The
statuses are exactly ``passed``, ``warning``, ``failed`` and ``requires_review``.
No confidence value is synthesized — the checks are deterministic counts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from blackbook.document_intelligence.models import CanonicalDocument

_SUSPICIOUS = re.compile(r"[�\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass
class QualityReport:
    status: str = "passed"
    issues: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)

    @property
    def ok_to_index(self) -> bool:
        return self.status in {"passed", "warning"}

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "issues": list(self.issues),
            "metrics": dict(self.metrics),
        }


def evaluate(doc: CanonicalDocument) -> QualityReport:
    """Evaluate one canonical document."""
    pages = doc.pages
    page_count = len(pages)
    text_chars = sum(len(p.text.strip()) for p in pages)
    empty_pages = sum(1 for p in pages if not p.text.strip())
    text_pages = page_count - empty_pages
    table_cells = sum(len(t.rows) * max(1, len(t.headers)) for t in doc.tables)
    suspicious = len(_SUSPICIOUS.findall(doc.text))
    chars_per_page = text_chars / page_count if page_count else 0.0

    metrics = {
        "page_count": page_count,
        "text_chars": text_chars,
        "chars_per_page": round(chars_per_page, 1),
        "empty_pages": empty_pages,
        "page_coverage": round(text_pages / page_count, 3) if page_count else 0.0,
        "heading_count": len(doc.headings),
        "table_count": len(doc.tables),
        "table_cells": table_cells,
        "form_field_count": len(doc.forms),
        "image_count": sum(p.image_count for p in pages),
        "suspicious_chars": suspicious,
    }
    issues: list[str] = []
    status = "passed"

    if text_chars == 0 and not doc.tables and not doc.forms:
        if metrics["image_count"] > 0:
            issues.append(
                "no extractable text but the document has images; it looks "
                "scanned and OCR was not run (use deep mode with Tesseract)"
            )
            status = "requires_review"
        else:
            issues.append("no extractable text, tables or form fields")
            status = "failed"
    elif chars_per_page < 20 and metrics["image_count"] > 0:
        issues.append(
            "page text is sparse and the document contains images; it may be a "
            "scanned document and no OCR was run"
        )
        status = "requires_review"

    if page_count and empty_pages:
        if empty_pages == page_count and status != "requires_review":
            issues.append("every page is empty")
            status = "failed"
        elif empty_pages / page_count > 0.3:
            issues.append(f"{empty_pages}/{page_count} pages have no text")
            if status == "passed":
                status = "requires_review"
        else:
            issues.append(f"{empty_pages}/{page_count} pages have no text")
            if status == "passed":
                status = "warning"

    # Page references are the citation contract; a block that points outside
    # the document would produce an unresolvable citation.
    invalid_refs = [
        b.page for b in doc.blocks if b.page is not None and not (1 <= b.page <= page_count)
    ]
    if invalid_refs:
        issues.append(f"{len(invalid_refs)} block(s) reference an invalid page")
        status = "failed"

    if page_count >= 3 and not doc.headings:
        issues.append("no headings recovered from a multi-page document")
        status = "warning" if status == "passed" else status

    if text_chars and suspicious / max(1, text_chars) > 0.02:
        issues.append("more than 2% of extracted characters are control/replacement characters")
        status = "warning" if status == "passed" else status

    # Duplicate pages usually mean a broken extraction pass, not a document.
    nonempty = [p.text.strip() for p in pages if len(p.text.strip()) > 200]
    if len(nonempty) >= 4 and len(set(nonempty)) / len(nonempty) < 0.6:
        issues.append("a large share of page text is duplicated")
        status = "requires_review" if status != "failed" else status

    for warning in doc.extraction_warnings:
        if "error" in warning.lower() or "failed" in warning.lower():
            issues.append(f"parser reported: {warning}")
            status = "warning" if status == "passed" else status

    return QualityReport(status=status, issues=issues, metrics=metrics)
