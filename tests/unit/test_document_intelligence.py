"""Document Intelligence: parsing, quality, citations and incremental ingest."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from blackbook.config import DocumentsConfig, Settings
from blackbook.document_intelligence.engine import DocumentEngine
from blackbook.document_intelligence.parsers.base import ParserError
from blackbook.document_intelligence.pipeline import (
    DocumentPipeline,
    DocumentQualityError,
)
from blackbook.document_intelligence.quality import evaluate
from blackbook.document_intelligence.safety import DocumentRejected
from blackbook.storage.database import Database


def _settings(tmp_path: Path) -> Settings:
    root = tmp_path / "documents"
    root.mkdir()
    return Settings(
        home=tmp_path / "home",
        documents=DocumentsConfig(roots=[str(root)]),
    )


def _pdf(path: Path, *, pages: int = 2, title: str = "Synthetic Report") -> Path:
    doc = pymupdf.open()
    for number in range(1, pages + 1):
        page = doc.new_page()
        page.insert_text((72, 72), f"{number}. Section {number}", fontsize=18)
        page.insert_text(
            (72, 110),
            f"Body text for page {number}. " * 8,
            fontsize=11,
        )
        page.insert_text(
            (72, 150), "python -c 'print(1)'", fontname="courier", fontsize=9
        )
    doc.set_metadata({"title": title, "author": "fixture"})
    doc.save(path)
    doc.close()
    return path


def _scanned_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 80), False)
    pix.clear_with(180)
    page.insert_image(pymupdf.Rect(72, 72, 372, 372), pixmap=pix)
    doc.save(path)
    doc.close()
    return path


def test_pdf_parse_preserves_structure_and_pages(tmp_path):
    settings = _settings(tmp_path)
    pdf = _pdf(Path(settings.documents.roots[0]) / "report.pdf")  # type: ignore[index]
    parser = _pipeline(tmp_path, settings)
    outcome = parser.parse(str(pdf))
    assert outcome["format"] == "pdf"
    assert outcome["page_count"] == 2
    assert outcome["title"] == "Synthetic Report"
    assert outcome["heading_count"] >= 1
    assert outcome["quality"]["status"] == "passed"
    assert all(b["page"] in {1, 2} for b in outcome["blocks"])
    assert any(b["block_type"] == "code" for b in outcome["blocks"])
    assert outcome["parser"] == "pymupdf"


def _pipeline(tmp_path: Path, settings: Settings) -> DocumentEngine:
    return DocumentEngine(Database(tmp_path / "data.db"), settings)


def test_ingest_is_incremental_and_reprocess_replaces_chunks(tmp_path):
    settings = _settings(tmp_path)
    pdf = _pdf(Path(settings.documents.roots[0]) / "report.pdf")  # type: ignore[index]
    engine = _pipeline(tmp_path, settings)

    first = engine.ingest(str(pdf))
    assert first["status"] == "indexed"
    assert first["chunks"] > 0
    second = engine.ingest(str(pdf))
    assert second["status"] == "unchanged"
    assert second["doc_id"] == first["doc_id"]

    # Change the file: a new hash must replace the old chunks, not append.
    doc = pymupdf.open(str(pdf))
    doc[0].insert_text((72, 400), "An added paragraph changes the file hash.", fontsize=11)
    doc.saveIncr()
    doc.close()
    third = engine.ingest(str(pdf))
    assert third["status"] == "indexed"
    assert third["document_id"] != first["document_id"]
    assert engine.status(doc_id=third["doc_id"])["chunks"] == third["chunks"]

    page = engine.page_read(doc_id=third["doc_id"], page=1)
    assert "added paragraph" in page["text"]


def test_failed_quality_is_not_indexed(tmp_path):
    settings = _settings(tmp_path)
    blank = Path(settings.documents.roots[0]) / "blank.pdf"  # type: ignore[index]
    doc = pymupdf.open()
    doc.new_page()
    doc.save(blank)
    doc.close()

    pipeline = DocumentPipeline(Database(tmp_path / "data.db"), settings)
    with pytest.raises(DocumentQualityError):
        pipeline.ingest(str(blank))
    assert pipeline.db.get_document_by_external("documents", "blank.pdf") is None


def test_scanned_pdf_requires_review_without_ocr(tmp_path):
    settings = _settings(tmp_path)
    scanned = _scanned_pdf(Path(settings.documents.roots[0]) / "scan.pdf")  # type: ignore[index]
    engine = _pipeline(tmp_path, settings)
    parsed = engine.parse(str(scanned))
    assert parsed["quality"]["status"] == "requires_review"
    assert any("scan" in w.lower() or "ocr" in w.lower() for w in parsed["quality"]["issues"])
    # The default ingest path refuses it; an explicit force accepts it.
    pipeline = DocumentPipeline(Database(tmp_path / "data.db"), settings)
    with pytest.raises(DocumentQualityError):
        pipeline.ingest(str(scanned))
    forced = pipeline.ingest(str(scanned), force=True)
    assert forced.status == "indexed"


def test_corrupt_pdf_and_path_escape_are_rejected(tmp_path):
    settings = _settings(tmp_path)
    root = Path(settings.documents.roots[0])  # type: ignore[arg-type]
    corrupt = root / "fake.pdf"
    corrupt.write_text("this is not a pdf")
    engine = _pipeline(tmp_path, settings)
    with pytest.raises(DocumentRejected):
        engine.inspect(str(corrupt))
    with pytest.raises(DocumentRejected):
        engine.inspect("/etc/passwd")

    link = root / "link.pdf"
    link.symlink_to("/etc/passwd")
    with pytest.raises(DocumentRejected):
        engine.inspect(str(link))


def test_markdown_and_html_structure_and_tables(tmp_path):
    settings = _settings(tmp_path)
    root = Path(settings.documents.roots[0])  # type: ignore[arg-type]
    markdown = root / "notes.md"
    markdown.write_text(
        "# Title\n\n## Commands\n\nUse `whoami`.\n\n"
        "| Tool | Use |\n|---|---|\n| nmap | scan |\n"
    )
    engine = _pipeline(tmp_path, settings)
    parsed = engine.parse(str(markdown))
    assert parsed["title"] == "Title"
    assert parsed["heading_count"] == 2
    assert parsed["table_count"] == 1
    assert parsed["quality"]["status"] == "passed"

    html = root / "page.html"
    html.write_text(
        "<html><head><title>HTML Doc</title></head><body>"
        "<h1>Intro</h1><p>Body.</p><table><tr><th>A</th><th>B</th></tr>"
        "<tr><td>1</td><td>2</td></tr></table></body></html>"
    )
    parsed = engine.parse(str(html))
    assert parsed["title"] == "HTML Doc"
    assert parsed["table_count"] == 1


def test_compare_reports_similarity_and_deltas(tmp_path):
    settings = _settings(tmp_path)
    root = Path(settings.documents.roots[0])  # type: ignore[arg-type]
    one = _pdf(root / "one.pdf", pages=1)
    two = _pdf(root / "two.pdf", pages=2)
    engine = _pipeline(tmp_path, settings)
    compared = engine.compare(str(one), str(two))
    assert compared["a"]["page_count"] == 1
    assert compared["b"]["page_count"] == 2
    assert 0.0 <= compared["text_similarity"] <= 1.0
    assert compared["same_content_hash"] is False


def test_transaction_rollback_leaves_no_document(tmp_path, monkeypatch):
    settings = _settings(tmp_path)
    pdf = _pdf(Path(settings.documents.roots[0]) / "report.pdf")  # type: ignore[index]
    pipeline = DocumentPipeline(Database(tmp_path / "data.db"), settings)

    def boom(doc_id, chunks):
        raise RuntimeError("write failed")

    monkeypatch.setattr(pipeline.db, "replace_chunks", boom)
    with pytest.raises(RuntimeError):
        pipeline.ingest(str(pdf))
    assert pipeline.db.get_document_by_external("documents", "report.pdf") is None


def test_quality_invalid_page_reference_fails():
    from blackbook.document_intelligence.models import Block, CanonicalDocument, Page

    document = CanonicalDocument(
        document_id="x",
        source_path="x",
        content_hash="x",
        title="x",
        format="pdf",
        pages=[Page(number=1, text="hello world")],
        blocks=[Block(text="bad", page=9)],
    )
    document.finalize()
    assert evaluate(document).status == "failed"


def test_pdf_acroform_fields_are_extracted(tmp_path):
    settings = _settings(tmp_path)
    path = Path(settings.documents.roots[0]) / "form.pdf"  # type: ignore[index]
    doc = pymupdf.open()
    page = doc.new_page()
    widget = pymupdf.Widget()
    widget.field_name = "username"
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.rect = pymupdf.Rect(72, 72, 220, 100)
    widget.field_value = "alice"
    widget.field_label = "User"
    page.add_widget(widget)
    doc.save(path)
    doc.close()

    parsed = _pipeline(tmp_path, settings).parse(str(path))
    assert parsed["form_field_count"] == 1
    assert parsed["forms"][0]["name"] == "username"
    assert parsed["forms"][0]["field_type"] == "text"
    assert parsed["forms"][0]["value"] == "alice"
    assert parsed["forms"][0]["uncertain"] is False


def test_encrypted_pdf_fails_explicitly(tmp_path):
    settings = _settings(tmp_path)
    path = Path(settings.documents.roots[0]) / "secret.pdf"  # type: ignore[index]
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "secret text")
    doc.save(
        path,
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        user_pw="user",
    )
    doc.close()

    with pytest.raises(ParserError, match="encrypted"):
        _pipeline(tmp_path, settings).parse(str(path))


def test_ruled_pdf_table_is_preserved(tmp_path):
    settings = _settings(tmp_path)
    path = Path(settings.documents.roots[0]) / "table.pdf"  # type: ignore[index]
    doc = pymupdf.open()
    page = doc.new_page()
    for x in (72, 200, 330):
        page.draw_line((x, 72), (x, 150))
    for y in (72, 110, 150):
        page.draw_line((72, y), (330, y))
    for text, x, y in (
        ("Host", 72, 72),
        ("Port", 200, 72),
        ("10.0.0.1", 72, 110),
        ("445", 200, 110),
    ):
        page.insert_text((x + 5, y + 25), text, fontsize=10)
    doc.save(path)
    doc.close()

    parsed = _pipeline(tmp_path, settings).parse(str(path))
    assert parsed["table_count"] == 1
    table = parsed["tables"][0]
    assert table["headers"] == ["Host", "Port"]
    assert table["row_count"] == 1
    assert table["page"] == 1
