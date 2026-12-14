# Document Intelligence Architecture

## Position in BlackBook

Document Intelligence is a parser-side subsystem. It does not own documents,
ids, chunks, storage, embeddings, citations or the graph. It turns one untrusted
file into a canonical, provenance-rich representation, then feeds the existing
`documents`/`chunks` pipeline.

```
untrusted file
  -> safety.validate_file()          roots, size, magic, zip expansion, symlinks
  -> registry.parser_for()           format + mode + explicit override
  -> parser.parse()                  CanonicalDocument
  -> quality.evaluate()              passed | warning | failed | requires_review
  -> cache.put()                     sha256-keyed normalized extraction
  -> pipeline._chunks()              existing Chunk model, sections + pages
  -> Database.upsert_document()
     Database.replace_chunks()        one transaction
  -> optional embed_missing_chunks()
```

## Module map

```
src/blackbook/document_intelligence/
  __init__.py          public exports
  models.py            Block, Page, Table, FormField, ExtractionStatistics,
                       CanonicalDocument
  safety.py            path containment, magic bytes, size/zip limits, sha256
  quality.py           deterministic QualityReport
  registry.py          parser selection, fallback, inspect_path
  cache.py             sha256-keyed parsed-document JSON cache
  pipeline.py          canonical -> existing DB models; incremental ingest
  engine.py            inspect/parse/ingest/reprocess/status/quality/page/compare,
                       bounded background jobs
  mcp_tools.py         eight document_* tool implementations
  parsers/
    base.py            DocumentParser protocol, ParserError
    pdf.py             PyMuPDF structure + pypdf AcroForm fields + optional OCR
    docling.py         optional deep-mode/extra-format adapter
    office.py          optional DOCX/XLSX/PPTX adapters
    html.py            BeautifulSoup adapter
    text.py            Markdown/plain-text adapter
  integrations/
    llamaindex.py      optional transient Document construction only
```

## Canonical model

`CanonicalDocument` carries:

- `document_id` — sha256 of the source file bytes (stable identity)
- `content_hash` — sha256 of normalized text (change detection)
- `source_path`, `title`, `format`
- `pages` — number, text, ordered blocks, image count, OCR flag
- `blocks` — text, type (`text|heading|table|code|form_field`), page,
  section breadcrumb, metadata
- `headings`, `tables`, `forms`
- `metadata`, `parser`, `parser_version`
- `extraction_warnings`, `extraction_statistics`
- `raw_text` — parser output retained separately from normalized blocks

Tables retain headers, rows, page and section. Form fields retain name, type,
options and value. A missing value is `value=None` with `uncertain=True`; no
confidence score is invented.

## Parser selection

| Format | Lightweight | Deep | Fallback |
|---|---|---|---|
| PDF | PyMuPDF (+ pypdf forms when AcroForm exists) | Docling if installed, else PyMuPDF + Tesseract OCR attempt on image-only pages | PyMuPDF |
| HTML | BeautifulSoup | same | text |
| Markdown / txt / rst | stdlib | same | — |
| DOCX / XLSX / PPTX | python-docx / openpyxl / python-pptx | same | — |
| other | Docling if installed | Docling | — |

An explicit `parser` argument overrides selection. A failed preferred parser is
retried once with the format baseline; the failure is prepended to
`extraction_warnings`, so a fallback result can never pretend to come from the
preferred parser.

## Quality gate

`quality.evaluate()` is deterministic; it reports counts, not model scores.

- `failed` — no text/tables/forms and no images; every page empty; invalid page
  references. Never indexed.
- `requires_review` — image-only/scanned input without OCR; more than 30% empty
  pages; duplicate page text. Indexed only with explicit `force=True`.
- `warning` — some empty pages, no headings in a multi-page document,
  suspicious-character ratio, parser warning.
- `passed` — none of the above.

Page references are validated against the page count because citations are the
product. Invalid references are a hard failure.

## Storage mapping

- `documents.source_id = "documents"` (created on first use)
- `documents.external_id` — path relative to its document root, else basename
- `documents.content_hash` — canonical text hash
- `documents.metadata` — file sha256, document id, format, parser, page/heading/
  table/form counts, quality report, warnings, extraction statistics
- `chunks` — one row per text block group, table or code block; `page` and
  `section_path` preserved; `metadata.source_path` and `metadata.kind` added
- chunk `content_hash` — existing `normalized_hash`

Because this is the same table set used by `knowledge_search`,
`knowledge_source` and the graph, document chunks are immediately searchable
and citable.

## Incremental behavior and cache

- A file's sha256 is checked before parsing. If the stored document metadata has
  the same hash and `force=False`, ingestion returns `unchanged` without parsing.
- Otherwise the parsed-document cache is consulted by the same sha256. Cache
  hits skip extraction but still pass through quality checks and chunking.
- A changed file gets a new `content_hash`; `upsert_document()` updates the row
  and `replace_chunks()` deletes the old chunks in the same transaction.
- A failed parse or a failed write rolls the session back; previously indexed
  content is untouched.
- The cache is disposable (`~/.blackbook/cache/documents/`) and pruned to
  `cache_max_entries`.

## Concurrency and event loop

`server.py` registers the `document_*` tools as `async` functions and runs the
engine methods through `anyio.to_thread.run_sync`, so parsing never blocks the
MCP event loop. `document_ingest`/`document_reprocess` additionally accept
`background=true`, which queues work on a lazily created
`ThreadPoolExecutor(max_workers=documents.workers)` and returns a job id for
`document_status`.

## Resource modes

- **Lightweight** (default): text, headings, code, ruled tables, forms, no OCR.
  `find_tables()` is skipped unless the page has at least two vector drawings.
- **Deep**: layout-aware Docling when installed; image-only PDF pages attempt
  OCR through PyMuPDF/Tesseract. Heavy models are imported lazily and never
  downloaded at startup.

Configuration (`Settings.documents`):

```yaml
documents:
  roots: ["~/.blackbook/documents"]
  max_file_bytes: 104857600
  max_pages: 2000
  workers: 2
  batch_size: 20
  timeout_seconds: 300
  cache_max_entries: 500
  mode: lightweight
  enable_ocr: false
```

## Optional LlamaIndex

`integrations/llamaindex.py` provides `available()`, `integration_status()` and
`to_llamaindex_documents()`. It constructs transient `llama_index.core.Document`
objects from canonical blocks and nothing else: no vector store, no persistence,
no embedding pipeline, no competing registry. BlackBook runs unchanged when the
package is absent.

## Error model

- `DocumentRejected(ValueError)` — path/size/magic/zip/containment failure.
- `ParserError(RuntimeError)` — a parser could not read the document, with an
  install hint when an optional library is missing.
- `DocumentQualityError(ValueError)` — quality gate refused indexing; carries
  the `QualityReport`.
- MCP tools propagate these as explicit tool errors; no partial index is left
  behind.
