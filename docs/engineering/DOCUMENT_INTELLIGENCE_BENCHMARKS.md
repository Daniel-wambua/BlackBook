# Document Intelligence Benchmarks

Measured 2026-12-13 on the release build. These are real local measurements,
not estimates. They describe one machine and one synthetic corpus and should not
be read as a general performance guarantee.

## Environment

| Item | Value |
|---|---|
| Host | Kali Linux, kernel 7.2.15+kali-amd64 |
| Python | 3.13.15 |
| PyMuPDF | 1.28.2 |
| pypdf | 6.15.0 |
| Docling | not installed |
| LlamaIndex Core | not installed |
| Office libraries | not installed during measurement (installed later for test verification) |
| CPU / RAM | not recorded (single run) |

## Method

`scripts/bench-documents.py` generates synthetic PDFs with PyMuPDF: numbered
headings at 18 pt, five body paragraphs per page, and one monospaced command per
page. Each measurement is the median of three runs. Timing runs are performed
without `tracemalloc`, because allocation tracing distorts wall-clock time;
peak traced memory is measured in a separate pass.

Two paths are compared:

1. **Old PDFAdapter** — `ingestion/pdf.py`, extraction plus its structural
   chunking, no database write.
2. **New parser** — safety validation + parser registry + PyMuPDF extraction +
   canonical model, no database write.
3. **New ingest** — the full Document Intelligence path: validation, parse,
   quality, chunking and SQLite writes, using a fresh database and cache per
   run (cold).

Every result also checks that all chunk/block page references are inside the
document's page range (`citations_ok`).

## Results

### 1-page PDF

| Path | Median | Pages/s | Chunks | Peak traced memory | Citations |
|---|---:|---:|---:|---:|---|
| Old PDFAdapter | 6.4 ms | 157.4 | 2 | 17.6 KiB | valid |
| New parser | 6.2 ms | 160.9 | — | 1,042.5 KiB | valid |
| New ingest (cold) | 20.2 ms | 49.6 | 2 | 1,092.5 KiB | valid |

### 10-page PDF

| Path | Median | Pages/s | Chunks | Peak traced memory | Citations |
|---|---:|---:|---:|---:|---|
| Old PDFAdapter | 24.9 ms | 401.8 | 20 | 56.8 KiB | valid |
| New parser | 39.9 ms | 250.4 | — | 1,087.3 KiB | valid |
| New ingest (cold) | 37.6 ms | 266.3 | 20 | 1,139.9 KiB | valid |

### Text completeness

| Pages | Old chars | New chars | Ratio |
|---:|---:|---:|---:|
| 1 | 489 | 489 | 100.0% |
| 10 | 4,915 | 4,897 | 99.6% |

The small 10-page difference is trailing whitespace normalization in the
canonical `Page.text` values; no body content is missing.

### Heading and code recovery

Both paths recovered 1 heading and 1 code block per page (10/10 for the
10-page document) because both use `pdf_structure.analyze_page`. The canonical
path additionally records block-level page and section provenance.

### Tables

The synthetic corpus contains no ruled tables. Table recovery is exercised by
the HTML and Office tests instead; those fixtures produce the expected
`table_count`. Lightweight PDF table detection requires at least two vector
drawings on the page (a drawn grid). Borderless/ruleless table reconstruction is
delegated to Docling deep mode and was not measured here.

### OCR

OCR was not measured: the `tesseract` binary was not verified on this host.
Deep mode attempts `page.get_textpage_ocr()` on image-only pages and records a
warning when Tesseract is unavailable. No OCR confidence score is produced or
claimed.

## Docling comparison

**Not run.** Docling is an optional extra and was not installed in the build
environment. The adapter is implemented and import-guarded, but no numeric
claim is made about its speed, layout quality or OCR quality. To measure it on a
machine where it is installed:

```bash
pip install "blackbook-mcp[documents]"
blackbook documents parse report.pdf --mode deep
```

## LlamaIndex comparison

**Not run.** `llama-index-core` was not installed. The integration is limited to
transient `Document` construction and is not part of the measured path; there is
no LlamaIndex vector store to benchmark.

## Office formats

DOCX, XLSX and PPTX tests skip when the optional libraries are absent (they were
absent in this environment). The parsers are implemented against python-docx,
openpyxl and python-pptx and are covered by tests that run whenever those extras
are installed. No extraction-time claim is made for them.

## Interpretation

- Lightweight extraction is at parity with the old PDF adapter for a single
  page and roughly 1.6× slower for 10 pages in this fixture, because the new
  path adds file hashing, signature validation, canonical block construction and
  quality accounting.
- A cold ingest is ~20 ms for 1 page and ~38 ms for 10 pages on this fixture;
  most of the 1-page cost is opening/migrating a fresh SQLite database, which a
  real long-lived server pays once.
- Incremental re-ingest of an unchanged file avoids extraction entirely: the
  file sha256 matches the stored document and returns `unchanged`.
- Memory peaks are under ~1.2 MiB traced for these fixtures. Docling and
  sentence-transformers are the heavy consumers and are lazy-loaded only when
  explicitly enabled.
