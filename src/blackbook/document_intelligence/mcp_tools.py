"""Implementation of the ``document_*`` MCP tools."""

from __future__ import annotations

from blackbook.config import Settings
from blackbook.document_intelligence.engine import DocumentEngine
from blackbook.mcp.document_schemas import (
    DocumentCompareInput,
    DocumentCompareOutput,
    DocumentIngestInput,
    DocumentIngestOutput,
    DocumentInspectInput,
    DocumentInspectOutput,
    DocumentPageReadInput,
    DocumentPageReadOutput,
    DocumentParseInput,
    DocumentParseOutput,
    DocumentQualityInput,
    DocumentQualityOutput,
    DocumentReprocessInput,
    DocumentStatusInput,
    DocumentStatusOutput,
)
from blackbook.storage.database import Database


class DocumentTools:
    """Read-only over external targets; writes only to BlackBook's own index."""

    def __init__(self, db: Database, settings: Settings):
        self.engine = DocumentEngine(db, settings)

    def document_inspect(self, inp: DocumentInspectInput) -> DocumentInspectOutput:
        return DocumentInspectOutput(**self.engine.inspect(inp.path))

    def document_parse(self, inp: DocumentParseInput) -> DocumentParseOutput:
        return DocumentParseOutput(
            **self.engine.parse(
                inp.path,
                mode=inp.mode,
                parser=inp.parser,
                max_blocks=inp.max_blocks,
            )
        )

    def document_ingest(self, inp: DocumentIngestInput) -> DocumentIngestOutput:
        result = self.engine.ingest(
            inp.path,
            force=inp.force,
            mode=inp.mode,
            parser=inp.parser,
            background=inp.background,
        )
        return _ingest_output(result)

    def document_reprocess(self, inp: DocumentReprocessInput) -> DocumentIngestOutput:
        result = self.engine.reprocess(
            path=inp.path,
            doc_id=inp.doc_id,
            parser=inp.parser,
            mode=inp.mode,
            background=inp.background,
        )
        return _ingest_output(result)

    def document_status(self, inp: DocumentStatusInput) -> DocumentStatusOutput:
        return DocumentStatusOutput(
            **self.engine.status(job_id=inp.job_id, doc_id=inp.doc_id)
        )

    def document_quality(self, inp: DocumentQualityInput) -> DocumentQualityOutput:
        return DocumentQualityOutput(
            **self.engine.quality(path=inp.path, doc_id=inp.doc_id)
        )

    def document_page_read(self, inp: DocumentPageReadInput) -> DocumentPageReadOutput:
        return DocumentPageReadOutput(
            **self.engine.page_read(
                path=inp.path, doc_id=inp.doc_id, page=inp.page
            )
        )

    def document_compare(self, inp: DocumentCompareInput) -> DocumentCompareOutput:
        return DocumentCompareOutput(
            **self.engine.compare(inp.path_a, inp.path_b)
        )


def _ingest_output(result: dict) -> DocumentIngestOutput:
    if "job_id" in result and result.get("created_at") is not None:
        # A queued background job, not an ingest result.
        return DocumentIngestOutput(
            status=str(result.get("status", "")),
            job_id=str(result.get("job_id", "")),
            kind=str(result.get("kind", "")),
            path=str(result.get("path", "")),
            error=str(result.get("error", "")),
        )
    return DocumentIngestOutput(**result)
