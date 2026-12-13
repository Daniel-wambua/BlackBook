"""Schemas for the ``document_*`` MCP tools.

Inputs are strict; paths are further constrained at runtime to the configured
document roots. Outputs are structured, but parser-specific payloads stay in
``dict`` fields so a new parser does not force a schema migration.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

Mode = Literal["lightweight", "deep"]


class DocumentInspectInput(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class DocumentInspectOutput(BaseModel):
    path: str
    format: str
    size_bytes: int
    document_id: str
    parser: str
    supported: bool
    docling_available: bool


class DocumentParseInput(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    mode: Mode = "lightweight"
    parser: str = ""
    max_blocks: int = Field(default=50, ge=0, le=500)


class DocumentParseOutput(BaseModel):
    document_id: str
    path: str
    title: str
    format: str
    parser: str
    parser_version: str
    page_count: int
    text_chars: int
    empty_pages: int
    heading_count: int
    table_count: int
    image_count: int
    form_field_count: int
    headings: list[str]
    warnings: list[str]
    metadata: dict[str, Any]
    quality: dict[str, Any]
    fallback_used: bool
    blocks: list[dict[str, Any]]
    block_count: int
    forms: list[dict[str, Any]]
    tables: list[dict[str, Any]]
    elapsed_seconds: float


class DocumentIngestInput(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    force: bool = False
    mode: Mode = "lightweight"
    parser: str = ""
    background: bool = False


class DocumentReprocessInput(BaseModel):
    path: str = ""
    doc_id: int | None = Field(default=None, ge=1)
    parser: str = ""
    mode: Mode = "lightweight"
    background: bool = False

    @model_validator(mode="after")
    def _one_target(self) -> "DocumentReprocessInput":
        if not self.path and self.doc_id is None:
            raise ValueError("provide path or doc_id")
        return self


class DocumentIngestOutput(BaseModel):
    status: str
    doc_id: int | None = None
    document_id: str = ""
    title: str = ""
    format: str = ""
    page_count: int = 0
    chunks: int = 0
    parser: str = ""
    quality: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    embedded: int = 0
    elapsed_seconds: float = 0.0
    # Present when the work was queued instead of completed in-band.
    job_id: str = ""
    kind: str = ""
    path: str = ""
    error: str = ""


class DocumentStatusInput(BaseModel):
    job_id: str = ""
    doc_id: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _one_target(self) -> "DocumentStatusInput":
        if not self.job_id and self.doc_id is None:
            raise ValueError("provide job_id or doc_id")
        return self


class DocumentStatusOutput(BaseModel):
    job_id: str = ""
    kind: str = ""
    status: str = ""
    path: str = ""
    created_at: float | None = None
    started_at: float | None = None
    finished_at: float | None = None
    result: dict[str, Any] | None = None
    error: str = ""
    doc_id: int | None = None
    document_id: str = ""
    title: str = ""
    format: str = ""
    parser: str = ""
    page_count: int = 0
    heading_count: int = 0
    table_count: int = 0
    form_field_count: int = 0
    chunks: int = 0
    quality: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class DocumentQualityInput(BaseModel):
    path: str = ""
    doc_id: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _one_target(self) -> "DocumentQualityInput":
        if not self.path and self.doc_id is None:
            raise ValueError("provide path or doc_id")
        return self


class DocumentQualityOutput(BaseModel):
    status: str
    issues: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    doc_id: int | None = None
    document_id: str = ""
    path: str = ""
    source: str = ""


class DocumentPageReadInput(BaseModel):
    path: str = ""
    doc_id: int | None = Field(default=None, ge=1)
    page: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _one_target(self) -> "DocumentPageReadInput":
        if not self.path and self.doc_id is None:
            raise ValueError("provide path or doc_id")
        return self


class DocumentPageReadOutput(BaseModel):
    document_id: str
    path: str
    title: str
    page: int
    page_count: int
    text: str
    blocks: list[dict[str, Any]]
    image_count: int
    ocr_used: bool


class DocumentCompareInput(BaseModel):
    path_a: str = Field(min_length=1, max_length=4096)
    path_b: str = Field(min_length=1, max_length=4096)


class DocumentCompareOutput(BaseModel):
    a: dict[str, Any]
    b: dict[str, Any]
    text_similarity: float
    same_content_hash: bool
    heading_delta: int
    table_delta: int
