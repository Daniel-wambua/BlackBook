"""Markdown and plain-text parsing (stdlib only)."""

from __future__ import annotations

import re
import time
from pathlib import Path

from blackbook.document_intelligence.models import (
    Block,
    CanonicalDocument,
    Page,
    Table,
)
from blackbook.document_intelligence.parsers.base import ParserError
from blackbook.document_intelligence.safety import sha256_file
from blackbook.ingestion.base import content_hash

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^```")


class TextParser:
    name = "text"
    version = "stdlib"

    def parse(self, path: str, fmt: str, *, deep: bool = False) -> CanonicalDocument:
        started = time.perf_counter()
        file_path = Path(path)
        try:
            raw = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise ParserError(f"cannot read text file: {exc}") from exc

        blocks: list[Block] = []
        tables: list[Table] = []
        sections: list[str] = []
        title = file_path.stem
        lines = raw.splitlines()
        i = 0
        paragraph: list[str] = []

        def flush() -> None:
            if paragraph:
                text = " ".join(" ".join(paragraph).split())
                if text:
                    blocks.append(
                        Block(text=text, page=1, section_path=list(sections))
                    )
                paragraph.clear()

        while i < len(lines):
            line = lines[i]
            if _FENCE.match(line):
                flush()
                i += 1
                code: list[str] = []
                while i < len(lines) and not _FENCE.match(lines[i]):
                    code.append(lines[i])
                    i += 1
                if code:
                    blocks.append(
                        Block(text="\n".join(code), block_type="code", page=1,
                              section_path=list(sections))
                    )
                i += 1
                continue
            heading = _HEADING.match(line)
            if heading:
                flush()
                text = heading.group(2).strip()
                if text:
                    level = len(heading.group(1))
                    sections = sections[: level - 1] + [text]
                    if not blocks and title == file_path.stem:
                        title = text
                    blocks.append(
                        Block(text=text, block_type="heading", page=1,
                              section_path=list(sections))
                    )
                i += 1
                continue
            if "|" in line and i + 1 < len(lines) and _is_separator(lines[i + 1]):
                flush()
                header = _cells(line)
                rows = []
                i += 2
                while i < len(lines) and "|" in lines[i] and lines[i].strip():
                    rows.append(_cells(lines[i]))
                    i += 1
                table = Table(headers=header, rows=rows, page=1,
                              section_path=list(sections))
                tables.append(table)
                blocks.append(
                    Block(text=table.to_markdown(), block_type="table", page=1,
                          section_path=list(sections))
                )
                continue
            if not line.strip():
                flush()
            else:
                paragraph.append(line)
            i += 1
        flush()

        if not blocks:
            raise ParserError("no readable text content")
        text = "\n\n".join(b.text for b in blocks)
        doc = CanonicalDocument(
            document_id=sha256_file(file_path),
            source_path=str(file_path),
            content_hash=content_hash(text),
            title=title,
            format=fmt,
            pages=[Page(number=1, text=text, blocks=blocks)],
            blocks=blocks,
            tables=tables,
            metadata={"page_numbers": False},
            parser=self.name,
            parser_version=self.version,
            extraction_warnings=[
                f"{fmt} has no physical pages; citations use page 1"
            ],
            raw_text=raw,
        )
        doc.finalize(time.perf_counter() - started)
        return doc


def _is_separator(line: str) -> bool:
    cells = _cells(line)
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c) for c in cells)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]
