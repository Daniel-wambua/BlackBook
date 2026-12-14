"""BlackBook document intelligence.

Optional parsers and orchestration only. BlackBook still owns document ids,
chunks, SQLite/FTS5, embeddings, citations and the graph — this package feeds
that index and never replaces it.
"""

from blackbook.document_intelligence.engine import DocumentEngine
from blackbook.document_intelligence.models import CanonicalDocument
from blackbook.document_intelligence.pipeline import DocumentPipeline
from blackbook.document_intelligence.quality import QualityReport, evaluate

__all__ = [
    "CanonicalDocument",
    "DocumentEngine",
    "DocumentPipeline",
    "QualityReport",
    "evaluate",
]
