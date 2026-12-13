"""Office parsing (skipped when the optional libraries are absent)."""

from __future__ import annotations

from pathlib import Path

import pytest

from blackbook.config import DocumentsConfig, Settings
from blackbook.document_intelligence.engine import DocumentEngine
from blackbook.storage.database import Database


def _engine(tmp_path: Path) -> tuple[DocumentEngine, Path]:
    root = tmp_path / "documents"
    root.mkdir()
    settings = Settings(
        home=tmp_path / "home",
        documents=DocumentsConfig(roots=[str(root)]),
    )
    return DocumentEngine(Database(tmp_path / "data.db"), settings), root


def test_docx_headings_tables_and_ingest(tmp_path):
    docx = pytest.importorskip("docx", reason="python-docx needed")
    engine, root = _engine(tmp_path)
    path = root / "report.docx"
    document = docx.Document()
    document.core_properties.title = "DOCX Report"
    document.add_heading("Findings", level=1)
    document.add_paragraph("The service binary is writable.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Host"
    table.cell(0, 1).text = "Port"
    table.cell(1, 0).text = "10.0.0.1"
    table.cell(1, 1).text = "445"
    document.save(path)

    parsed = engine.parse(str(path))
    assert parsed["title"] == "DOCX Report"
    assert parsed["heading_count"] >= 1
    assert parsed["table_count"] == 1
    assert parsed["quality"]["status"] in {"passed", "warning"}

    ingested = engine.ingest(str(path))
    assert ingested["status"] == "indexed"
    assert ingested["chunks"] > 0


def test_xlsx_sheets_become_tables(tmp_path):
    openpyxl = pytest.importorskip("openpyxl", reason="openpyxl needed")
    engine, root = _engine(tmp_path)
    path = root / "hosts.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Hosts"
    sheet.append(["Host", "Port"])
    sheet.append(["10.0.0.1", 445])
    workbook.save(path)

    parsed = engine.parse(str(path))
    assert parsed["page_count"] == 1
    assert parsed["table_count"] == 1
    assert parsed["tables"][0]["row_count"] == 1


def test_pptx_slides_and_tables(tmp_path):
    pptx = pytest.importorskip("pptx", reason="python-pptx needed")
    engine, root = _engine(tmp_path)
    path = root / "brief.pptx"
    presentation = pptx.Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Scope"
    table = slide.shapes.add_table(2, 2, 100, 100, 300, 100).table
    table.cell(0, 0).text = "Asset"
    table.cell(0, 1).text = "Owner"
    table.cell(1, 0).text = "api"
    table.cell(1, 1).text = "team"
    presentation.save(path)

    parsed = engine.parse(str(path))
    assert parsed["page_count"] == 1
    assert parsed["table_count"] == 1
    assert parsed["heading_count"] >= 1
