"""Optional LlamaIndex interop.

This module never becomes a storage backend. BlackBook keeps its own document
ids, chunks, SQLite/FTS5 index, embeddings and citations; LlamaIndex is only an
optional way to construct Documents/Nodes from an already-parsed document for
callers that want to reuse its transformations. It is imported lazily, so
BlackBook runs unchanged when it is not installed.
"""

from __future__ import annotations

import importlib.util
from typing import Any

from blackbook.document_intelligence.models import CanonicalDocument


def available() -> bool:
    return importlib.util.find_spec("llama_index") is not None


def integration_status() -> dict[str, Any]:
    if not available():
        return {
            "available": False,
            "role": "optional document/node construction only",
            "install": "pip install 'blackbook-mcp[documents]'",
        }
    return {
        "available": True,
        "role": "optional document/node construction only; no BlackBook storage is delegated",
    }


def to_llamaindex_documents(document: CanonicalDocument) -> list[Any]:
    """Convert canonical blocks into LlamaIndex Documents.

    Raises ``RuntimeError`` when LlamaIndex is not installed. The returned
    objects are transient; nothing is persisted.
    """
    if not available():
        raise RuntimeError(
            "LlamaIndex is not installed; run: pip install 'blackbook-mcp[documents]'"
        )
    from llama_index.core import Document

    return [
        Document(
            text=block.text,
            metadata={
                "document_id": document.document_id,
                "source_path": document.source_path,
                "page": block.page,
                "section_path": block.section_path,
                "block_type": block.block_type,
                "parser": document.parser,
            },
        )
        for block in document.blocks
        if block.text.strip()
    ]
