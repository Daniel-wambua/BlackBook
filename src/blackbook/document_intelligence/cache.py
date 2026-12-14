"""Parsed-document cache.

Keyed by the file's sha256, so a re-ingest of an unchanged file never parses
again, and the raw extraction stays auditable next to the normalized index.
The cache is disposable: a miss only costs one parse.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from blackbook.document_intelligence.models import CanonicalDocument

log = logging.getLogger(__name__)


class DocumentCache:
    def __init__(self, root: str | Path, max_entries: int = 500):
        self.root = Path(root)
        self.max_entries = max(1, max_entries)

    def _file(self, document_id: str) -> Path:
        return self.root / f"{document_id}.json"

    def get(self, document_id: str) -> CanonicalDocument | None:
        path = self._file(document_id)
        try:
            return CanonicalDocument.from_dict(json.loads(path.read_text()))
        except FileNotFoundError:
            return None
        except Exception as exc:
            log.warning("ignoring unreadable document cache %s: %s", path, exc)
            return None

    def put(self, document: CanonicalDocument) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            target = self._file(document.document_id)
            tmp = target.with_suffix(".tmp")
            tmp.write_text(json.dumps(document.to_dict()))
            os.replace(tmp, target)
            self._prune()
        except Exception as exc:  # cache failure must never fail an ingest
            log.warning("could not write document cache: %s", exc)

    def _prune(self) -> None:
        files = sorted(
            self.root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        for stale in files[self.max_entries :]:
            try:
                stale.unlink()
            except OSError:
                pass

    def clear(self) -> int:
        count = 0
        for path in self.root.glob("*.json"):
            try:
                path.unlink()
                count += 1
            except OSError:
                pass
        return count
