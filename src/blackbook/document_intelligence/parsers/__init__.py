"""Lazy-import parser implementations."""

from blackbook.document_intelligence.parsers.base import (
    DocumentParser,
    ParserError,
    heading_block,
)

__all__ = ["DocumentParser", "ParserError", "heading_block"]
