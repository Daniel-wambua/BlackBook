"""Untrusted-file validation.

Documents are hostile input. Nothing reaches a parser until it has passed a
path-containment check, a size limit and a magic-byte check. Paths are
resolved before the containment check, so a symlink cannot walk out of a root.
"""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

from blackbook.utils.paths import is_within

# Extension -> accepted magic prefixes. Text formats have no reliable magic, so
# they are checked for NUL bytes instead (a text file cannot contain NUL).
_MAGIC: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF-",),
    "docx": (b"PK\x03\x04",),
    "xlsx": (b"PK\x03\x04",),
    "pptx": (b"PK\x03\x04",),
    "html": (b"<!doctype html", b"<html", b"<HTML"),
    "htm": (b"<!doctype html", b"<html", b"<HTML"),
}


class DocumentRejected(ValueError):
    """Raised when a file fails validation; the message is user-facing."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_format(path: Path) -> str:
    return path.suffix.lower().lstrip(".")


def resolve_within(path: str | Path, roots: list[str | Path]) -> Path:
    """Resolve ``path`` and require it to live under one of ``roots``."""
    candidate = Path(path).expanduser().resolve(strict=False)
    allowed = [Path(r).expanduser().resolve(strict=False) for r in roots if str(r)]
    if not allowed:
        raise DocumentRejected("no document roots are configured")
    if not any(is_within(candidate, root) for root in allowed):
        raise DocumentRejected(
            f"path is outside the configured document roots: {path}"
        )
    return candidate


def validate_file(
    path: str | Path,
    roots: list[str | Path],
    *,
    max_bytes: int,
    max_uncompressed_ratio: int = 10,
) -> Path:
    """Validate a path for parsing and return its resolved form."""
    resolved = resolve_within(path, roots)
    if not resolved.exists():
        raise DocumentRejected(f"file not found: {path}")
    if not resolved.is_file():
        raise DocumentRejected(f"not a regular file: {path}")
    size = resolved.stat().st_size
    if size == 0:
        raise DocumentRejected(f"empty file: {path}")
    if size > max_bytes:
        raise DocumentRejected(
            f"file exceeds the {max_bytes} byte limit: {path} ({size} bytes)"
        )

    fmt = detect_format(resolved)
    head = resolved.open("rb").read(4096)
    if b"\x00" in head and fmt not in _MAGIC:
        raise DocumentRejected(f"binary content is not a supported document: {path}")
    if fmt in _MAGIC:
        lowered = head.lower()
        if not any(prefix.lower() in lowered for prefix in _MAGIC[fmt]):
            raise DocumentRejected(f"file signature does not match .{fmt}: {path}")

    # Zip-based office files: cap the *uncompressed* total so a small file
    # cannot expand into gigabytes when a parser inflates it.
    if fmt in {"docx", "xlsx", "pptx"}:
        try:
            with zipfile.ZipFile(resolved) as zf:
                total = sum(i.file_size for i in zf.infolist())
        except zipfile.BadZipFile as exc:
            raise DocumentRejected(f"corrupt zip container: {path}") from exc
        if total > max_bytes * max_uncompressed_ratio:
            raise DocumentRejected(
                f"archive expands beyond the safety limit: {path} ({total} bytes)"
            )
    return resolved
