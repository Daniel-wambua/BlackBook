# Document Intelligence Audit

Audit date: 2026-12-13
Repository state: branch `feat/gitbook-and-function-index-sources`, clean working
tree before changes. Package version was `0.9.0` in `pyproject.toml` and
`src/blackbook/__init__.py`.

## 1. Existing architecture

BlackBook is an MCP knowledge server over one local SQLite database. The
important existing pieces:

- `src/blackbook/server.py` — FastMCP wiring (stdio and streamable-http),
  `/health` and landing page, tool/resource/prompt registration.
- `src/blackbook/mcp/` — Pydantic schemas, tool implementations, resources,
  prompts, auth and bind-safety.
- `src/blackbook/ingestion/` — `SourceAdapter` interface, per-source adapters,
  `ParsedDocument`, and `IngestionPipeline`.
- `src/blackbook/retrieval/` — FTS5 lexical retrieval, optional semantic
  retrieval, hybrid merge, reranking, structural chunking, normalized dedup.
- `src/blackbook/storage/` — SQLite connection, migrations, models and every
  persistence operation.
- `src/blackbook/knowledge/` — citation resolution, vocabulary/ATT&CK index,
  graph, case layer, query log.
- `src/blackbook/cli/` — Typer commands (`ingest`, `search`, `stats`,
  `sources`, `doctor`, `serve`, `embed`, `eval`, `graph-*`, `case-export`,
  `backup`, `version`).

Before this release: 14,286 lines under `src/`, 7,536 lines under `tests/`,
and a passing baseline suite (the README badge then recorded 404 tests). The SQLite schema includes `sources`, `documents`,
`chunks`, `chunks_fts`, embeddings, graph entities/relationships, cases,
observations and the query log.

## 2. Existing ingestion flow

```
SourceAdapter.fetch() -> SourceAdapter.iter_documents()
  -> ParsedDocument(external_id, title, text, metadata, chunks?)
  -> IngestionPipeline._ingest_document()
       content_hash(text) change detection
       adapter chunks or chunk_markdown()
       normalized-hash dedup
       db.upsert_document() + db.replace_chunks() in one session
  -> optional embed_missing_chunks()
  -> db.mark_source_fetched()
```

`ParsedDocument` is source-agnostic but flat: text plus optional chunks and a
metadata dict. There is no first-class page/block/table/field model, so a parser
that recovers structure must encode it into chunk metadata.

## 3. Existing parsers

| Input | Implementation | Notes |
|---|---|---|
| PDF | `ingestion/pdf.py` + `pdf_structure.py` (PyMuPDF) | Per-page text, font-size/numbering heading detection, monospace code blocks, metadata, page citations. Scanned PDFs log a warning and return `None`. No forms, no tables, no OCR. |
| HTML | `ingestion/website.py` (BeautifulSoup) | Website crawl path; headings and links heuristically cleaned. |
| Markdown | `ingestion/github_md.py`, `gitbook.py`, `github_base.py` | Source-specific fetching plus markdown chunking. |
| RSS / STIX / catalogs | `rss.py`, `attack.py`, `gtfobins.py`, `lolbas.py`, `loobins.py`, `wadcoms.py`, `function_index.py` | Structured source adapters, not general document parsers. |
| PDF extra structure | `pdf_structure.py` | Headings and code blocks only; no table geometry. |

## 4. Extraction weaknesses found

1. Scanned PDFs are dropped (`return None`), so a user-supplied scan silently
   never reaches the index.
2. Interactive PDF form fields are never read.
3. Tables are not preserved; table text becomes ordinary paragraphs.
4. DOCX, XLSX and PPTX have no ingestion path.
5. There is no quality gate: a parser returning partially broken text is
   indexed without a second opinion.
6. There is no parse cache, so a forced run re-parses every file.
7. The flat model cannot express block types, section hierarchy and page
   provenance together.
8. `PDFAdapter` reads a whole configured directory; there is no per-file,
   path-restricted ingest surface for an agent.
9. Parser identity/version and partial-failure warnings are not recorded.

## 5. Database ownership

`storage/database.py` owns the only SQLite connection and every write. It
enables WAL, foreign keys, `busy_timeout`, `check_same_thread=False`, and a
re-entrant write lock. `session()` commits or rolls back atomically.
`documents` has a foreign key to `sources`, and `chunks` cascade from
`documents`; replacing a document's chunks deletes its embeddings.

Any new subsystem must therefore write through `Database`, never open its own
store.

## 6. Indexing interfaces

- Chunk input: `retrieval.chunking.RawChunk(text, section_path, ordinal, page,
  kind)`.
- DB chunk input: `storage.models.Chunk(doc_id, ordinal, text, section_path,
  page, token_estimate, content_hash, metadata)`.
- Change detection: `documents.content_hash` (sha256 of document text).
- Dedup: `retrieval.dedup.normalized_hash`.
- Embeddings: `embeddings.try_build_embedder` and
  `embeddings.embed_missing_chunks`; the embedder is optional and lazily loaded.
- Retrieval reads `chunks`/`chunks_fts`; citations resolve through
  `knowledge.sources` and `SourceRef`.

## 7. Proposed integration points

1. **Parser boundary** — new canonical model and parser registry; no change to
   `SourceAdapter` or existing adapters.
2. **Chunk boundary** — canonical blocks are converted to the existing
   `Chunk` model with page and section breadcrumbs.
3. **Storage boundary** — write `documents`/`chunks` through `Database` under
   the `documents` source id. No second registry, vector store or embedding
   pipeline.
4. **MCP boundary** — register eight `document_*` tools on the existing
   FastMCP instance; wrap parsing in `anyio.to_thread.run_sync`.
5. **CLI boundary** — add a `documents` Typer sub-app and a `launcher` command.
6. **Optional layers** — Docling, LlamaIndex and Office libraries are lazy
   imports with explicit install hints.

## 8. Compatibility risks

| Risk | Mitigation |
|---|---|
| Existing tool-count tests | Updated to the 20 registered tools. |
| Existing PDF adapter behavior | Left untouched; Document Intelligence is additive. |
| Second document registry | Rejected; both paths write `documents`/`chunks`. |
| SQLite write contention | Uses `Database.session()` and the existing write lock. |
| Missing optional libraries | Import-guarded; parsers raise `ParserError` with install hints. |
| Duplicate ingestion | File sha256 in document metadata and the parse cache prevent reprocessing. |
| Page semantics for Office/HTML | Logical page anchors + explicit warning; never invented physical pages. |
| Heavy imports at startup | Docling/LlamaIndex/Office imports occur only inside a parse call. |
| `find_tables()` cost | Lightweight mode runs it only on pages with at least two drawings. |

## 9. Versioning implications

`0.10.0` is a feature release: new MCP tools and CLI commands, no removals.
Historical changelog entries and tags are not rewritten. The package metadata,
runtime constant, CLI `version`, `/health` payload, README and tests are
synchronized to `0.10.0`; `CHANGELOG.md` records the release.
