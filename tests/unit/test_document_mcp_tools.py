"""MCP document tools: schemas, path restrictions, jobs and error handling."""

from __future__ import annotations

import time
from pathlib import Path

import pymupdf
import pytest
from pydantic import ValidationError

from blackbook.config import DocumentsConfig, Settings
from blackbook.document_intelligence.mcp_tools import DocumentTools
from blackbook.mcp.document_schemas import (
    DocumentCompareInput,
    DocumentIngestInput,
    DocumentInspectInput,
    DocumentPageReadInput,
    DocumentParseInput,
    DocumentQualityInput,
    DocumentStatusInput,
)
from blackbook.storage.database import Database


def _pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "1. Intro", fontsize=18)
    page.insert_text((72, 110), "Body text that is long enough to be indexed. " * 4)
    doc.save(path)
    doc.close()
    return path


@pytest.fixture()
def tools(tmp_path):
    root = tmp_path / "documents"
    root.mkdir()
    settings = Settings(
        home=tmp_path / "home",
        documents=DocumentsConfig(roots=[str(root)]),
    )
    return DocumentTools(Database(tmp_path / "data.db"), settings), root


def test_inspect_parse_ingest_status_quality_page_read(tools):
    doc_tools, root = tools
    pdf = _pdf(root / "report.pdf")

    inspected = doc_tools.document_inspect(DocumentInspectInput(path=str(pdf)))
    assert inspected.format == "pdf"
    assert inspected.supported is True

    parsed = doc_tools.document_parse(DocumentParseInput(path=str(pdf)))
    assert parsed.quality["status"] == "passed"
    assert parsed.page_count == 1

    ingested = doc_tools.document_ingest(DocumentIngestInput(path=str(pdf)))
    assert ingested.status == "indexed"
    assert ingested.chunks > 0

    status = doc_tools.document_status(
        DocumentStatusInput(doc_id=ingested.doc_id)
    )
    assert status.title == inspected.document_id or status.document_id == inspected.document_id
    assert status.quality["status"] == "passed"

    quality = doc_tools.document_quality(
        DocumentQualityInput(doc_id=ingested.doc_id)
    )
    assert quality.status == "passed"
    assert quality.source == "stored"

    page = doc_tools.document_page_read(
        DocumentPageReadInput(doc_id=ingested.doc_id, page=1)
    )
    assert "Body text" in page.text

    compared = doc_tools.document_compare(
        DocumentCompareInput(path_a=str(pdf), path_b=str(pdf))
    )
    assert compared.same_content_hash is True


def test_path_restriction_and_schema_validation(tools):
    doc_tools, _ = tools
    with pytest.raises(ValueError):
        doc_tools.document_inspect(DocumentInspectInput(path="/etc/passwd"))
    with pytest.raises(ValidationError):
        DocumentStatusInput()
    with pytest.raises(ValidationError):
        DocumentParseInput(path="")
    with pytest.raises(ValidationError):
        DocumentPageReadInput(path="x", page=0)


def test_background_job_reports_completion(tools):
    doc_tools, root = tools
    pdf = _pdf(root / "job.pdf")
    queued = doc_tools.document_ingest(
        DocumentIngestInput(path=str(pdf), background=True)
    )
    assert queued.job_id
    assert queued.status in {"queued", "running", "completed"}

    deadline = time.time() + 10
    while time.time() < deadline:
        job = doc_tools.document_status(
            DocumentStatusInput(job_id=queued.job_id)
        )
        if job.status in {"completed", "failed"}:
            break
        time.sleep(0.02)
    assert job.status == "completed"
    assert job.result["status"] == "indexed"
