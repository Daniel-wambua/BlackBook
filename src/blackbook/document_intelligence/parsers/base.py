"""Parser interface and shared helpers."""

from __future__ import annotations

from typing import Protocol

from blackbook.document_intelligence.models import Block, CanonicalDocument


class ParserError(RuntimeError):
    """A parser could not read the document; the message is user-facing."""


class DocumentParser(Protocol):
    name: str
    version: str

    def parse(self, path: str, fmt: str, *, deep: bool = False) -> CanonicalDocument:
        """Extract one validated file. Must raise :class:`ParserError` on failure."""


def heading_block(
    text: str, page: int | None, sections: list[str], level: int = 1
) -> tuple[Block, list[str]]:
    """Return a heading block and the updated section breadcrumb.

    Kept here so every parser produces the same section semantics.
    """
    text = " ".join(text.split())
    sections = sections[: max(0, level - 1)] + [text]
    return (
        Block(text=text, block_type="heading", page=page, section_path=list(sections)),
        sections,
    )
