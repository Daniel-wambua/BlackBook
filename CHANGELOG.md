# Changelog

All notable changes to BlackBook MCP. Versions follow semantic versioning.
Historical entries are not rewritten; earlier releases remain in git history
and in the tags they were published under.

## [0.10.0] - 2026-12-13

### Added

- **Document Intelligence Engine** (`src/blackbook/document_intelligence/`)
  - Canonical parser-independent model: pages, ordered blocks, headings,
    tables, form fields, metadata, parser identity/version, warnings and
    extraction statistics.
  - Parser registry with controlled fallback: PyMuPDF (PDF baseline), pypdf
    (AcroForm fields), BeautifulSoup (HTML), stdlib (Markdown/text), optional
    Docling (deep mode and extra formats), optional python-docx/openpyxl/
    python-pptx (DOCX/XLSX/PPTX).
  - Per-page provenance: every block and table keeps its page number and
    section breadcrumb; form fields keep name, type, options and value.
  - Quality gate with `passed`, `warning`, `failed` and `requires_review`.
    `failed` extraction is never indexed; `requires_review` requires `--force`.
  - Parsed-document cache keyed by file sha256, so unchanged files are not
    re-parsed. Incremental ingest replaces chunks atomically.
  - Optional deep mode with OCR through PyMuPDF's Tesseract integration; no
    OCR confidence is synthesized.
  - Bounded background jobs with status reporting.
- **Eight MCP tools**: `document_inspect`, `document_parse`, `document_ingest`,
  `document_reprocess`, `document_status`, `document_quality`,
  `document_page_read`, `document_compare`. All paths are restricted to
  `documents.roots`; parsing is offloaded from the event loop.
- **Kali Linux desktop integration**: freedesktop entry, official-logo icon set
  (16–512 px and an honest raster-wrapper SVG), user/system installers, and an
  uninstaller that removes integration files only.
- `blackbook documents {inspect,parse,ingest,status,quality,compare}` and
  `blackbook launcher` CLI commands.
- Optional extras: `documents`, `documents-office`, `icons`.
- Engineering documentation: audit, architecture, benchmarks, desktop
  integration and implementation changelog.

### Changed

- Version raised from 0.9.0 to 0.10.0 in package metadata, runtime constant,
  CLI output, health endpoint, README, docs and tests.
- PDF extraction now detects ruled tables and interactive form fields, and no
  longer silently drops a scanned PDF: it reports `requires_review` instead.
- `document_*` is a second ingestion path; it writes the existing
  `documents`/`chunks` tables and does **not** create a second index or vector
  store.

### Security

- File magic, size, uncompressed-zip-size, symlink-escape and path-containment
  checks run before any parser.
- No URL fetching, no script execution and no writes to source documents.
- Retrieved document text remains evidence, never instructions.

### Compatibility

- Existing knowledge tools, resources and prompts are unchanged. The MCP tool
  count grows from 12 to 20.
- Docling, LlamaIndex, Office and Pillow remain optional. Core BlackBook still
  installs and runs with PyMuPDF only.
- PDF citations remain `(page, section)`; DOCX/XLSX/HTML/Markdown use page 1 as
  a logical anchor, and this limitation is recorded in extraction warnings.

### Known limitations

- Docling and LlamaIndex were not installed in the build environment used for
  this release, so their adapters are implemented and import-guarded but were
  not executed against a live model. See the benchmarks document.
- DOCX/XLSX/PPTX remain optional; their tests skip when `documents-office` is
  not installed. They were installed and passed in the local v0.10.0
  verification run.
- Deep-mode OCR depends on the system `tesseract-ocr` package; when absent the
  parser reports the failure and does not index empty pages.
- Lightweight PDF table detection requires a drawn grid; borderless tables are
  left to Docling deep mode.
- `documents.timeout_seconds` is a configured resource limit; parsing runs in a
  worker thread and is not force-killed mid-call.
- The generated `assets/icons/blackbook.svg` is a raster wrapper around the
  official PNG, not a vector redraw.
