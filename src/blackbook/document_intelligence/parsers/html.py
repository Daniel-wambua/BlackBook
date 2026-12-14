"""HTML parsing via BeautifulSoup (already a BlackBook dependency)."""

from __future__ import annotations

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

_HEADINGS = {f"h{i}": i for i in range(1, 7)}
_BLOCK_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "table"]


class HTMLParser:
    name = "beautifulsoup"
    version = "bs4"

    def parse(self, path: str, fmt: str, *, deep: bool = False) -> CanonicalDocument:
        started = time.perf_counter()
        file_path = Path(path)
        raw = file_path.read_text(encoding="utf-8", errors="replace")
        try:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(raw, "lxml")
        except Exception as exc:
            raise ParserError(f"cannot parse HTML: {exc}") from exc

        for tag in soup(["script", "style", "noscript", "template"]):
            tag.decompose()

        title = ""
        if soup.title and soup.title.string:
            title = soup.title.string.strip()
        if not title:
            h1 = soup.find("h1")
            title = h1.get_text(" ", strip=True) if h1 else file_path.stem

        body = soup.body or soup
        blocks: list[Block] = []
        tables: list[Table] = []
        sections: list[str] = []
        page_text: list[str] = []
        for element in body.find_all(_BLOCK_TAGS):
            tag = element.name
            if tag in _HEADINGS:
                text = " ".join(element.get_text(" ", strip=True).split())
                if not text:
                    continue
                level = _HEADINGS[tag]
                sections = sections[: level - 1] + [text]
                blocks.append(
                    Block(text=text, block_type="heading", page=1,
                          section_path=list(sections), metadata={"tag": tag})
                )
                page_text.append(text)
            elif tag == "pre":
                text = element.get_text("\n", strip=True)
                if text:
                    blocks.append(
                        Block(text=text, block_type="code", page=1,
                              section_path=list(sections))
                    )
                    page_text.append(text)
            elif tag == "table":
                table = _html_table(element, sections)
                if table:
                    tables.append(table)
                    blocks.append(
                        Block(text=table.to_markdown(), block_type="table", page=1,
                              section_path=list(sections))
                    )
                    page_text.append(table.to_markdown())
            else:
                text = " ".join(element.get_text(" ", strip=True).split())
                if text:
                    blocks.append(
                        Block(text=text, page=1, section_path=list(sections),
                              metadata={"tag": tag})
                    )
                    page_text.append(text)

        if not blocks:  # documents without body structure (plain HTML fragments)
            text = " ".join(body.get_text(" ", strip=True).split())
            if text:
                blocks.append(Block(text=text, page=1))
                page_text.append(text)

        text = "\n\n".join(page_text)
        doc = CanonicalDocument(
            document_id=sha256_file(file_path),
            source_path=str(file_path),
            content_hash=content_hash(text),
            title=title,
            format="html",
            pages=[Page(number=1, text=text, blocks=blocks)],
            blocks=blocks,
            tables=tables,
            metadata={"title_inferred": not bool(soup.title)},
            parser=self.name,
            parser_version=self.version,
            extraction_warnings=["HTML has no physical pages; citations use page 1"],
            raw_text=raw,
        )
        doc.finalize(time.perf_counter() - started)
        return doc


def _html_table(element, sections: list[str]) -> Table | None:
    rows = []
    for tr in element.find_all("tr"):
        cells = [
            " ".join(cell.get_text(" ", strip=True).split())
            for cell in tr.find_all(["th", "td"])
        ]
        if any(cells):
            rows.append(cells)
    if not rows:
        return None
    return Table(headers=rows[0], rows=rows[1:], page=1,
                 section_path=list(sections))
