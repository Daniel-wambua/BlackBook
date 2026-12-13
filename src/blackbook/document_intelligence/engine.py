"""Document intelligence engine: inspect, parse, ingest, read, compare.

The engine adds workflow on top of the parser registry and the existing
storage pipeline. Expensive work can run on a bounded thread pool so an MCP
call returns a job id instead of blocking the protocol loop.
"""

from __future__ import annotations

import difflib
import json
import logging
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from blackbook.config import Settings
from blackbook.document_intelligence.cache import DocumentCache
from blackbook.document_intelligence.models import CanonicalDocument
from blackbook.document_intelligence.pipeline import DocumentPipeline
from blackbook.document_intelligence.quality import evaluate
from blackbook.document_intelligence.registry import inspect_path, parse_with_fallback
from blackbook.document_intelligence.safety import DocumentRejected
from blackbook.storage.database import Database

log = logging.getLogger(__name__)


@dataclass
class Job:
    job_id: str
    kind: str
    status: str = "queued"  # queued | running | completed | failed
    path: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    result: dict[str, Any] | None = None
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class DocumentEngine:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.settings = settings
        self.pipeline = DocumentPipeline(
            db, settings, embed=bool(settings.embeddings.enabled)
        )
        self.cache = DocumentCache(
            settings.home / "cache" / "documents",
            settings.documents.cache_max_entries,
        )
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()
        self._pool: ThreadPoolExecutor | None = None

    # -- read-only operations ---------------------------------------------

    def inspect(self, path: str) -> dict[str, Any]:
        return inspect_path(
            path, self.pipeline.roots, max_bytes=self.settings.documents.max_file_bytes
        )

    def parse(
        self,
        path: str,
        *,
        mode: str = "",
        parser: str = "",
        max_blocks: int = 50,
    ) -> dict[str, Any]:
        cfg = self.settings.documents
        outcome = parse_with_fallback(
            path,
            self.pipeline.roots,
            max_bytes=cfg.max_file_bytes,
            mode=mode or cfg.mode,
            parser=parser,
        )
        document = outcome.document
        report = evaluate(document)
        return {
            **_summary(document),
            "quality": report.as_dict(),
            "fallback_used": outcome.fallback_used,
            "blocks": [asdict(b) for b in document.blocks[:max_blocks]],
            "block_count": len(document.blocks),
            "forms": [asdict(f) for f in document.forms],
            "tables": [
                {
                    "headers": t.headers,
                    "row_count": len(t.rows),
                    "page": t.page,
                    "section_path": t.section_path,
                }
                for t in document.tables
            ],
        }

    def page_read(
        self, *, path: str = "", doc_id: int | None = None, page: int = 1
    ) -> dict[str, Any]:
        document = self._load_document(path=path, doc_id=doc_id)
        if page < 1 or page > len(document.pages):
            raise ValueError(
                f"page {page} is outside 1..{len(document.pages)}"
            )
        found = document.pages[page - 1]
        return {
            "document_id": document.document_id,
            "path": document.source_path,
            "title": document.title,
            "page": found.number,
            "page_count": len(document.pages),
            "text": found.text,
            "blocks": [asdict(b) for b in found.blocks],
            "image_count": found.image_count,
            "ocr_used": found.ocr_used,
        }

    def quality(
        self, *, path: str = "", doc_id: int | None = None
    ) -> dict[str, Any]:
        if doc_id is not None:
            row = self.db.get_document(doc_id)
            if row is None:
                raise ValueError(f"document {doc_id} is not indexed")
            stored = _metadata(row).get("quality")
            if stored:
                return {
                    "doc_id": doc_id,
                    "document_id": _metadata(row).get("document_id", ""),
                    "path": row.get("path") or "",
                    "source": "stored",
                    **stored,
                }
        document = self._load_document(path=path, doc_id=doc_id)
        report = evaluate(document)
        return {
            "doc_id": doc_id,
            "document_id": document.document_id,
            "path": document.source_path,
            "source": "reparsed",
            **report.as_dict(),
        }

    def compare(self, path_a: str, path_b: str, *, max_blocks: int = 0) -> dict[str, Any]:
        cfg = self.settings.documents
        docs = []
        for path in (path_a, path_b):
            docs.append(
                parse_with_fallback(
                    path,
                    self.pipeline.roots,
                    max_bytes=cfg.max_file_bytes,
                    mode=cfg.mode,
                ).document
            )
        a, b = docs
        similarity = difflib.SequenceMatcher(
            None, a.text[:200_000], b.text[:200_000]
        ).ratio()
        return {
            "a": {**_summary(a), "quality": evaluate(a).as_dict()},
            "b": {**_summary(b), "quality": evaluate(b).as_dict()},
            "text_similarity": round(similarity, 4),
            "same_content_hash": a.content_hash == b.content_hash,
            "heading_delta": len(b.headings) - len(a.headings),
            "table_delta": len(b.tables) - len(a.tables),
        }

    # -- write operations --------------------------------------------------

    def ingest(
        self,
        path: str,
        *,
        force: bool = False,
        mode: str = "",
        parser: str = "",
        background: bool = False,
    ) -> dict[str, Any]:
        call = lambda: self.pipeline.ingest(  # noqa: E731
            path, force=force, mode=mode, parser=parser
        )
        if background:
            return self._submit("ingest", path, call).as_dict()
        return call().as_dict()

    def reprocess(
        self,
        *,
        path: str = "",
        doc_id: int | None = None,
        parser: str = "",
        mode: str = "",
        background: bool = False,
    ) -> dict[str, Any]:
        if not path:
            if doc_id is None:
                raise ValueError("provide path or doc_id")
            row = self.db.get_document(doc_id)
            if row is None:
                raise ValueError(f"document {doc_id} is not indexed")
            path = row.get("path") or ""
            if not path:
                raise ValueError(f"document {doc_id} has no stored path")
        call = lambda: self.pipeline.ingest(  # noqa: E731
            path, force=True, mode=mode, parser=parser
        )
        if background:
            return self._submit("reprocess", path, call).as_dict()
        return call().as_dict()

    def status(
        self, *, job_id: str = "", doc_id: int | None = None
    ) -> dict[str, Any]:
        if job_id:
            with self._lock:
                job = self._jobs.get(job_id)
            if job is None:
                raise ValueError(f"unknown job: {job_id}")
            return job.as_dict()
        if doc_id is None:
            raise ValueError("provide job_id or doc_id")
        row = self.db.get_document(doc_id)
        if row is None:
            raise ValueError(f"document {doc_id} is not indexed")
        meta = _metadata(row)
        return {
            "doc_id": doc_id,
            "document_id": meta.get("document_id", ""),
            "title": row["title"],
            "path": row.get("path") or "",
            "format": meta.get("format", ""),
            "parser": meta.get("parser", ""),
            "page_count": meta.get("page_count", 0),
            "heading_count": meta.get("heading_count", 0),
            "table_count": meta.get("table_count", 0),
            "form_field_count": meta.get("form_field_count", 0),
            "chunks": self.db.chunk_count(doc_id),
            "quality": meta.get("quality", {}),
            "warnings": meta.get("extraction_warnings", []),
        }

    def jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [job.as_dict() for job in self._jobs.values()]

    # -- internals ---------------------------------------------------------

    def _submit(
        self, kind: str, path: str, fn: Callable[[], Any]
    ) -> Job:
        job = Job(job_id=uuid.uuid4().hex[:12], kind=kind, path=path)
        with self._lock:
            self._jobs[job.job_id] = job
            while len(self._jobs) > 100:
                self._jobs.popitem(last=False)

        def run() -> None:
            job.status = "running"
            job.started_at = time.time()
            try:
                result = fn()
                job.result = result.as_dict() if hasattr(result, "as_dict") else result
                job.status = "completed"
            except Exception as exc:
                job.error = str(exc)
                job.status = "failed"
                log.warning("document %s job failed: %s", kind, exc)
            finally:
                job.finished_at = time.time()

        with self._lock:
            if self._pool is None:  # lazy: no worker threads on server start-up
                self._pool = ThreadPoolExecutor(
                    max_workers=max(1, self.settings.documents.workers),
                    thread_name_prefix="blackbook-doc",
                )
            pool = self._pool
        pool.submit(run)
        return job

    def _load_document(
        self, *, path: str = "", doc_id: int | None = None
    ) -> CanonicalDocument:
        if not path:
            if doc_id is None:
                raise ValueError("provide path or doc_id")
            row = self.db.get_document(doc_id)
            if row is None:
                raise ValueError(f"document {doc_id} is not indexed")
            path = row.get("path") or ""
            if not path:
                raise ValueError(f"document {doc_id} has no stored path")
            meta = _metadata(row)
            file_sha = meta.get("file_sha256")
            if file_sha:
                cached = self.cache.get(str(file_sha))
                if cached is not None:
                    return cached
        if not Path(path).exists():
            raise DocumentRejected(f"file not found: {path}")
        cfg = self.settings.documents
        return parse_with_fallback(
            path,
            self.pipeline.roots,
            max_bytes=cfg.max_file_bytes,
            mode=cfg.mode,
        ).document


def _summary(document: CanonicalDocument) -> dict[str, Any]:
    stats = document.extraction_statistics
    return {
        "document_id": document.document_id,
        "path": document.source_path,
        "title": document.title,
        "format": document.format,
        "parser": document.parser,
        "parser_version": document.parser_version,
        "page_count": stats.page_count,
        "text_chars": stats.text_chars,
        "empty_pages": stats.empty_pages,
        "heading_count": stats.heading_count,
        "table_count": stats.table_count,
        "image_count": stats.image_count,
        "form_field_count": stats.form_field_count,
        "headings": document.headings[:50],
        "warnings": list(document.extraction_warnings),
        "metadata": document.metadata,
        "elapsed_seconds": stats.elapsed_seconds,
    }


def _metadata(row: dict) -> dict:
    raw = row.get("metadata")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}
