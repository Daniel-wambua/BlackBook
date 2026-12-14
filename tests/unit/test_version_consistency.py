"""Release version consistency."""

from __future__ import annotations

import re
from pathlib import Path

import blackbook

ROOT = Path(__file__).resolve().parents[2]
VERSION = "0.10.0"


def test_runtime_package_and_readme_agree():
    assert blackbook.__version__ == VERSION
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert re.search(r'^version = "' + re.escape(VERSION) + r'"$', pyproject, re.M)
    readme = (ROOT / "README.md").read_text()
    assert f"# BlackBook MCP v{VERSION}" in readme
    assert f"version-{VERSION}" in readme


def test_changelog_records_the_release():
    changelog = (ROOT / "CHANGELOG.md").read_text()
    assert f"## [{VERSION}]" in changelog


def test_health_endpoint_reports_the_runtime_version():
    import asyncio

    import httpx

    from blackbook.config import Settings
    from blackbook.server import build_server
    from blackbook.storage.database import Database

    db = Database(":memory:")
    try:
        app = build_server(Settings(), db).streamable_http_app()

        async def get() -> httpx.Response:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://blackbook.test",
            ) as client:
                return await client.get("/health")

        payload = asyncio.run(get()).json()
        assert payload["version"] == VERSION
        assert "document_ingest" in payload["tools"]
    finally:
        db.close()
