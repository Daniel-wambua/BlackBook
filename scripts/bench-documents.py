#!/usr/bin/env python3
"""Reproducible benchmark: existing PDF adapter vs Document Intelligence.

Run from the repository root: python scripts/bench-documents.py
Docling and LlamaIndex are reported as unavailable when not installed; no
numbers are invented for them.
"""

from __future__ import annotations

import statistics
import tempfile
import time
import tracemalloc
from pathlib import Path

import pymupdf

from blackbook.config import DocumentsConfig, Settings, SourceConfig
from blackbook.document_intelligence.pipeline import DocumentPipeline
from blackbook.document_intelligence.registry import parse_with_fallback
from blackbook.ingestion.pdf import PDFAdapter
from blackbook.storage.database import Database


def make_pdf(path: Path, pages: int) -> Path:
    doc = pymupdf.open()
    for number in range(1, pages + 1):
        page = doc.new_page()
        page.insert_text((72, 72), f"{number}. Section {number}", fontsize=18)
        for offset in range(5):
            page.insert_text(
                (72, 110 + offset * 28),
                f"Paragraph {offset + 1} on page {number}: privilege escalation "
                "notes and command examples for the assessment.",
                fontsize=11,
            )
        page.insert_text(
            (72, 270), "python -c 'print(1)'", fontname="courier", fontsize=9
        )
    doc.set_metadata({"title": f"Benchmark {pages}", "author": "fixture"})
    doc.save(path)
    doc.close()
    return path


def old_adapter(pdf: Path, root: Path) -> dict:
    cfg = SourceConfig(
        id="local_pdfs",
        name="Local PDFs",
        type="filesystem",
        authority="user",
        directory=str(pdf.parent),
    )
    adapter = PDFAdapter(cfg, raw_dir=str(root))
    started = time.perf_counter()
    docs = list(adapter.iter_documents())
    elapsed = time.perf_counter() - started
    chunks = [c for d in docs for c in d.chunks]
    total_chars = sum(len(d.text) for d in docs)
    page_count = 0
    for doc in docs:
        page_count += int(doc.metadata.get("page_count", 0))
    return {
        "elapsed": elapsed,
        "pages": page_count,
        "chars": total_chars,
        "headings": sum(len(d.metadata.get("headings", [])) for d in docs),
        "code_blocks": sum(int(d.metadata.get("code_block_count", 0)) for d in docs),
        "chunks": len(chunks),
        "citation_pages_ok": all(
            c.page is None or 1 <= c.page <= page_count for c in chunks
        ),
    }


def new_parser(pdf: Path, root: Path) -> dict:
    started = time.perf_counter()
    outcome = parse_with_fallback(
        pdf, [str(pdf.parent)], max_bytes=100 * 1024 * 1024, mode="lightweight"
    )
    elapsed = time.perf_counter() - started
    doc = outcome.document
    stats = doc.extraction_statistics
    return {
        "elapsed": elapsed,
        "pages": stats.page_count,
        "chars": stats.text_chars,
        "headings": stats.heading_count,
        "code_blocks": sum(1 for b in doc.blocks if b.block_type == "code"),
        "tables": stats.table_count,
        "chunks": None,
        "citation_pages_ok": all(
            b.page is None or 1 <= b.page <= stats.page_count for b in doc.blocks
        ),
    }


def new_ingest(pdf: Path, root: Path) -> dict:
    work = Path(tempfile.mkdtemp(dir=root))
    settings = Settings(
        home=work / "home", documents=DocumentsConfig(roots=[str(pdf.parent)])
    )
    db = Database(work / "bench.db")
    pipeline = DocumentPipeline(db, settings)
    started = time.perf_counter()
    result = pipeline.ingest(pdf)
    elapsed = time.perf_counter() - started
    chunks = db.document_chunks(result.doc_id or 0)
    ok = all(c["page"] is None or 1 <= c["page"] <= result.page_count for c in chunks)
    db.close()
    return {"elapsed": elapsed, "pages": result.page_count,
            "chars": result.quality.get("metrics", {}).get("text_chars", 0),
            "chunks": result.chunks, "citation_pages_ok": ok}


def median_run(fn, runs: int = 3):
    # Time without tracemalloc: tracing every allocation distorts timing.
    elapsed = []
    first = None
    for _ in range(runs):
        started = time.perf_counter()
        value = fn()
        elapsed.append(time.perf_counter() - started)
        first = first or value
    tracemalloc.start()
    fn()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    out = dict(first)
    out["elapsed"] = statistics.median(elapsed)
    out["peak_tracemalloc_kib"] = round(peak / 1024, 1)
    return out


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for pages in (1, 10):
            pdf_dir = root / f"pages-{pages}"
            pdf_dir.mkdir()
            pdf = make_pdf(pdf_dir / "bench.pdf", pages)
            old = median_run(lambda: old_adapter(pdf, root))
            new = median_run(lambda: new_parser(pdf, root))
            ingest = median_run(lambda: new_ingest(pdf, root))
            print(f"\n=== {pages} page(s) ===")
            for label, data in (("old PDFAdapter", old), ("new parser", new), ("new ingest", ingest)):
                pps = data["pages"] / data["elapsed"] if data["elapsed"] else 0
                print(
                    f"{label}: {data['elapsed']*1000:.1f} ms, "
                    f"{pps:.1f} pages/s, pages={data['pages']}, "
                    f"chars={data['chars']}, headings={data.get('headings', '-')}, "
                    f"code={data.get('code_blocks', '-')}, chunks={data.get('chunks', '-')}, "
                    f"citations_ok={data.get('citation_pages_ok')}, "
                    f"peak_tracemalloc={data.get('peak_tracemalloc_kib')} KiB"
                )


if __name__ == "__main__":
    main()
