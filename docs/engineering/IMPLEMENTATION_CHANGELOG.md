# v0.10.0 Implementation Changelog

Release: `0.10.0` (from `0.9.0`)
Date: 2026-12-13

## Created

### Document Intelligence

- `src/blackbook/document_intelligence/__init__.py`
- `models.py` — canonical document/page/block/table/form/statistics model
- `safety.py` — path containment, magic bytes, size and zip-expansion limits
- `quality.py` — deterministic quality gate
- `registry.py` — parser selection, controlled fallback, `inspect_path`
- `cache.py` — sha256-keyed parsed-document cache
- `pipeline.py` — canonical to existing `documents`/`chunks`, incremental ingest
- `engine.py` — inspect/parse/ingest/reprocess/status/quality/page/compare,
  bounded background jobs
- `mcp_tools.py` — eight MCP tool implementations
- `parsers/base.py`, `pdf.py`, `docling.py`, `office.py`, `html.py`, `text.py`
- `integrations/llamaindex.py`

### MCP and CLI

- `src/blackbook/mcp/document_schemas.py` — strict input/output schemas
- `document_*` registrations in `src/blackbook/server.py`
- `blackbook documents {inspect,parse,ingest,status,quality,compare}` in
  `src/blackbook/cli/main.py`
- `blackbook launcher` terminal menu

### Desktop packaging

- `packaging/linux/blackbook.desktop`
- `scripts/install-desktop.sh`
- `scripts/uninstall-desktop.sh`
- `scripts/generate-icons.py`
- `assets/icons/` — 16, 24, 32, 48, 64, 128, 256, 512, `blackbook.png`,
  `blackbook.svg` (raster wrapper)

### Documentation and tests

- `CHANGELOG.md`
- `docs/engineering/DOCUMENT_INTELLIGENCE_AUDIT.md`
- `docs/engineering/DOCUMENT_INTELLIGENCE_ARCHITECTURE.md`
- `docs/engineering/DOCUMENT_INTELLIGENCE_BENCHMARKS.md`
- `docs/engineering/KALI_DESKTOP_INTEGRATION.md`
- `docs/engineering/IMPLEMENTATION_CHANGELOG.md` (this file)
- `scripts/bench-documents.py`
- `tests/unit/test_document_intelligence.py`
- `tests/unit/test_document_mcp_tools.py`
- `tests/unit/test_document_office.py`
- `tests/unit/test_desktop_packaging.py`
- `tests/unit/test_version_consistency.py`

## Modified

- `pyproject.toml` — version `0.10.0`; extras `documents`, `documents-office`,
  `icons`
- `src/blackbook/__init__.py` — `__version__ = "0.10.0"`
- `src/blackbook/config.py` — `DocumentsConfig`; `documents` setting; root
  expansion; root directory creation
- `src/blackbook/server.py` — document tool imports/registration; instructions
- `src/blackbook/cli/main.py` — documents sub-app and launcher
- `README.md` — title, badge, architecture diagram, install extras, document
  intelligence, desktop launcher, MCP tool table, layout, testing, roadmap
- `tests/unit/test_server.py` — expected tool set now 20 (12 knowledge + 8
  document)

## Dependencies

Core remains unchanged. New optional groups:

```toml
documents = ["pypdf>=5.0,<7.0", "docling>=2.0,<3.0", "llama-index-core>=0.11,<1.0"]
documents-office = ["python-docx>=1.1,<2.0", "openpyxl>=3.1,<4.0", "python-pptx>=1.0,<2.0"]
icons = ["Pillow>=10.0,<13.0"]
```

`pymupdf` was already a core dependency and remains the PDF baseline. No
document dependency was added to the core install.

## Preserved

- Every existing knowledge MCP tool, resource and prompt.
- `SourceAdapter`, `ParsedDocument`, `IngestionPipeline`, `PDFAdapter` and all
  source adapters.
- SQLite schema ownership, FTS5, embeddings, reranking, graph and citations.
- Existing CLI commands and their behavior.
- The official logo file, byte-for-byte.

## Verification

- Full test suite run after implementation: **452 passed, 0 skipped**
  (452 collected). The Office extras were installed for the local verification
  run, so the DOCX/XLSX/PPTX parser tests executed rather than skipping.
- `desktop-file-validate packaging/linux/blackbook.desktop` — accepted (two
  non-fatal category hints).
- Desktop install/uninstall exercised against an isolated `XDG_DATA_HOME`.
- Benchmark measurements recorded in
  `DOCUMENT_INTELLIGENCE_BENCHMARKS.md`; Docling/LlamaIndex/Office are reported
  as unavailable in the build environment rather than given invented numbers.
