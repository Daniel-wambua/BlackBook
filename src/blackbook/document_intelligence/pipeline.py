"""Index one parsed document through BlackBook's existing storage layer.

There is no second document registry and no LlamaIndex vector store here: this
writes the same ``documents``/``chunks`` rows the rest of BlackBook already
searches, so FTS5, semantic search, citations and the graph keep working.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from blackbook.config import Settings
from blackbook.document_intelligence.cache import DocumentCache
from blackbook.document_intelligence.models import CanonicalDocument
from blackbook.document_intelligence.quality import QualityReport, evaluate
from blackbook.document_intelligence.registry import ParseOutcome, parse_with_fallback
from blackbook.document_intelligence.safety import sha256_file, validate_file
from blackbook.retrieval.chunking import estimate_tokens
from blackbook.retrieval.dedup import normalized_hash
from blackbook.storage.database import Database
from blackbook.storage.models import Chunk, Document, Source

log = logging.getLogger(__name__)

SOURCE_ID = "documents"
SOURCE_NAME = "Document Intelligence"


class DocumentQualityError(ValueError):
    """Extraction quality failed; nothing was written to the index."""

    def __init__(self, report: QualityReport):
        self.report = report
        super().__init__(
            f"extraction quality is {report.status}: " + "; ".join(report.issues)
        )


@dataclass
class IngestResult:
    status: str  # indexed | unchanged
    doc_id: int | None = None
    document_id: str = ""
    title: str = ""
    format: str = ""
    page_count: int = 0
    chunks: int = 0
    parser: str = ""
    quality: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    embedded: int = 0
    elapsed_seconds: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "doc_id": self.doc_id,
            "document_id": self.document_id,
            "title": self.title,
            "format": self.format,
            "page_count": self.page_count,
            "chunks": self.chunks,
            "parser": self.parser,
            "quality": self.quality,
            "warnings": self.warnings,
            "embedded": self.embedded,
            "elapsed_seconds": self.elapsed_seconds,
        }


class DocumentPipeline:
    def __init__(self, db: Database, settings: Settings, *, embed: bool = False):
        self.db = db
        self.settings = settings
        self.embed = embed
        cfg = settings.documents
        self.cache = DocumentCache(settings.home / "cache" / "documents", cfg.cache_max_entries)

    @property
    def roots(self) -> list[str]:
        return list(self.settings.documents.roots)

    def ingest(
        self,
        path: str | Path,
        *,
        force: bool = False,
        mode: str = "",
        parser: str = "",
    ) -> IngestResult:
        started = time.perf_counter()
        cfg = self.settings.documents
        resolved = validate_file(path, self.roots, max_bytes=cfg.max_file_bytes)
        file_sha = sha256_file(resolved)
        external_id = self._external_id(resolved)

        existing = self.db.get_document_by_external(SOURCE_ID, external_id)
        if existing and not force:
            meta = _metadata(existing)
            if meta.get("file_sha256") == file_sha:
                return IngestResult(
                    status="unchanged",
                    doc_id=int(existing["doc_id"]),
                    document_id=str(meta.get("document_id", file_sha)),
                    title=existing["title"],
                    format=str(meta.get("format", "")),
                    page_count=int(meta.get("page_count", 0)),
                    chunks=self.db.chunk_count(int(existing["doc_id"])),
                    parser=str(meta.get("parser", "")),
                    quality=meta.get("quality", {}),
                    warnings=list(meta.get("extraction_warnings", [])),
                    elapsed_seconds=round(time.perf_counter() - started, 4),
                )

        document = None if force else self.cache.get(file_sha)
        if document is None:
            outcome: ParseOutcome = parse_with_fallback(
                resolved,
                self.roots,
                max_bytes=cfg.max_file_bytes,
                mode=mode or cfg.mode,
                parser=parser,
            )
            document = outcome.document
            if len(document.pages) > cfg.max_pages:
                raise DocumentQualityError(
                    QualityReport(
                        status="failed",
                        issues=[
                            f"page count {len(document.pages)} exceeds the "
                            f"{cfg.max_pages} page limit"
                        ],
                    )
                )
            self.cache.put(document)
        else:
            document.extraction_warnings.append("loaded from parsed-document cache")

        report = evaluate(document)
        if report.status == "failed" or (
            report.status == "requires_review" and not force
        ):
            raise DocumentQualityError(report)

        chunks = _chunks(document)
        # Only a write creates the source row; wiring the read-only tools must
        # not mutate the corpus (health/corpus counts stay stable).
        self._ensure_source()
        metadata = {
            "file_sha256": file_sha,
            "document_id": document.document_id,
            "format": document.format,
            "parser": document.parser,
            "parser_version": document.parser_version,
            "page_count": len(document.pages),
            "heading_count": len(document.headings),
            "table_count": len(document.tables),
            "form_field_count": len(document.forms),
            "quality": report.as_dict(),
            "extraction_warnings": document.extraction_warnings,
            "extraction_statistics": document.extraction_statistics.__dict__,
        }
        metadata.update(
            {k: v for k, v in document.metadata.items() if k not in metadata}
        )

        with self.db.session():
            doc_id = self.db.upsert_document(
                Document(
                    source_id=SOURCE_ID,
                    external_id=external_id,
                    title=document.title,
                    path=str(resolved),
                    content_hash=document.content_hash,
                    metadata=metadata,
                    categories=[document.format],
                )
            )
            self.db.replace_chunks(doc_id, chunks)

        embedded = 0
        if self.embed:
            embedded = self._embed_new_chunks()

        return IngestResult(
            status="indexed",
            doc_id=doc_id,
            document_id=document.document_id,
            title=document.title,
            format=document.format,
            page_count=len(document.pages),
            chunks=len(chunks),
            parser=document.parser,
            quality=report.as_dict(),
            warnings=list(document.extraction_warnings),
            embedded=embedded,
            elapsed_seconds=round(time.perf_counter() - started, 4),
        )

    # -- helpers -----------------------------------------------------------

    def _external_id(self, path: Path) -> str:
        for root in self.roots:
            try:
                return str(path.relative_to(Path(root).expanduser().resolve()))
            except ValueError:
                continue
        return path.name

    def _ensure_source(self) -> None:
        if self.db.get_source(SOURCE_ID) is not None:
            return
        with self.db.session():
            self.db.upsert_source(
                Source(
                    source_id=SOURCE_ID,
                    name=SOURCE_NAME,
                    authority="user",
                    source_type="filesystem",
                    url=None,
                )
            )

    def _embed_new_chunks(self) -> int:
        try:
            from blackbook.embeddings import embed_missing_chunks, try_build_embedder

            embedder = try_build_embedder(self.settings)
            if embedder is None:
                return 0
            return embed_missing_chunks(self.db, embedder, source_ids=[SOURCE_ID])
        except Exception as exc:
            log.warning("embedding skipped: %s", exc)
            return 0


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


def _chunks(document: CanonicalDocument, max_tokens: int = 400) -> list[Chunk]:
    """Turn canonical blocks into the existing chunk model, keeping citations."""
    chunks: list[Chunk] = []
    ordinal = 0
    sections: list[str] = []

    def emit(text: str, page: int | None, kind: str) -> None:
        nonlocal ordinal
        text = text.strip()
        if not text:
            return
        chunks.append(
            Chunk(
                doc_id=0,
                ordinal=ordinal,
                text=text,
                section_path=list(sections),
                page=page,
                token_estimate=estimate_tokens(text),
                content_hash=normalized_hash(text),
                metadata={"kind": kind, "source_path": document.source_path},
            )
        )
        ordinal += 1

    for page in document.pages:
        buffer: list[str] = []
        buffer_tokens = 0

        def flush() -> None:
            nonlocal buffer, buffer_tokens
            if buffer:
                emit("\n\n".join(buffer), page.number, "text")
                buffer = []
                buffer_tokens = 0

        for block in page.blocks:
            if block.block_type == "heading":
                flush()
                sections = list(block.section_path or [block.text])
                continue
            text = block.text.strip()
            if not text:
                continue
            if block.block_type in {"table", "code"}:
                flush()
                emit(text if block.block_type == "table" else f"```\n{text}\n```",
                     block.page or page.number, block.block_type)
                continue
            tokens = estimate_tokens(text)
            if buffer and buffer_tokens + tokens > max_tokens:
                flush()
            buffer.append(text)
            buffer_tokens += tokens
        flush()

    # Fill the document id at persistence time; replace_chunks sets doc_id.
    return chunks
