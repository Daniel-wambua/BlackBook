"""BlackBook configuration.

Configuration is loaded from three layers, in increasing priority:

1. Defaults defined in :class:`Settings`.
2. A YAML config file (``~/.blackbook/config.yaml`` by default).
3. Environment variables prefixed with ``BLACKBOOK_``.

Paths support ``~`` expansion. The settings object is the single source of
truth for the source registry (which sources exist, whether they are enabled,
and how they are fetched) and for retrieval behaviour.
"""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from ruamel.yaml import YAML


def expand_path(p: str | Path) -> Path:
    """Expand ``~`` and environment variables in a path, without requiring it
    to exist. Returned path is absolute (resolved as far as possible)."""
    s = os.path.expandvars(str(p))
    s = os.path.expanduser(s)
    return Path(s)


class SourceConfig(BaseModel):
    """Configuration for a single knowledge source."""

    id: str
    name: str
    enabled: bool = True
    # "git" (clone + parse), "website" (crawl/scrape), "filesystem" (local
    # files), "rss" (one configured feed), "gitbook" (a GitBook space, read via
    # its llms.txt index and per-page markdown), "function_index" (one HTML
    # page listing every item by name, plus a small page per item).
    type: Literal[
        "git", "website", "filesystem", "rss", "gitbook", "function_index"
    ] = "filesystem"
    # Source authority affects ranking weight and how results are presented.
    authority: Literal["official", "trusted", "user", "unknown"] = "unknown"
    # Optional category tags propagated to every chunk from this source.
    categories: list[str] = Field(default_factory=list)

    # git / website / RSS sources
    url: str | None = None
    # Optional RSS/Atom endpoint for a feed-backed source.
    feed_url: str | None = None
    ref: str | None = None  # git branch/tag/commit
    # Base URL of the published site for GitHub-markdown sources. When set,
    # page URLs map under it; when unset, URLs point at the GitHub blob page.
    site_url: str | None = None
    # Optional URL path prefix for generic website sources.
    path_prefix: str = ""
    # Ingest only this repo subtree (repo-relative, e.g. "docs"); "" = all.
    content_root: str = ""

    # filesystem sources
    directory: str | None = None
    # "" = adapter default ("**/*.pdf" for filesystem, "**/*.md" for
    # GitHub-markdown sources). GitHub sources may provide comma-separated
    # patterns, for example "**/*.md,**/*.txt".
    include_glob: str = ""
    # Comma-separated glob patterns (fnmatch semantics, "/"-separated
    # repo-relative paths) for files to skip even when include_glob matches.
    # Use to drop repo plumbing or link-index files from a GitHub source.
    exclude_glob: str = ""
    # When true, exact normalized chunk duplicates already present in the
    # corpus are skipped while preserving the first source's provenance.
    deduplicate_chunks: bool = False

    # function-index sources: keep only index entries whose name starts with one
    # of these prefixes ("" = keep every entry). Applied before max_files, so
    # the cap bounds the selected set rather than truncating the index order.
    include_prefixes: list[str] = Field(default_factory=list)

    # Fetch limits (security / cost control)
    max_files: int | None = None
    max_document_bytes: int = 200 * 1024 * 1024  # 200 MB per document cap
    # Politeness delay between HTTP requests when crawling a website source
    # (seconds). Applies per request, not per document.
    request_delay: float = 0.5

    @field_validator("id", "name", mode="before")
    @classmethod
    def _coerce_str(cls, v):
        # Safety net: YAML 1.1 can parse an id like ``0xdf`` as an integer
        # (hex). Coerce to string rather than crash. Config files should quote
        # such ids (``id: "0xdf"``) to preserve the intended spelling.
        return str(v) if v is not None else v


class EmbeddingsConfig(BaseModel):
    enabled: bool = False
    model: str = "sentence-transformers/all-MiniLM-L6-v2"
    device: str = "cpu"
    batch_size: int = 32


class RetrievalConfig(BaseModel):
    default_limit: int = 8
    max_limit: int = 50
    max_context_chunks: int = 12
    # Source-diversity: at most this many chunks may come from one document.
    per_document_cap: int = 2
    # At most this many results from one source, while other sources still have
    # something to offer. Not a hard truncation: slots the cap leaves empty are
    # filled from the set-aside hits, so a result set is never made shorter than
    # the caller asked for. Set to 0 to disable.
    per_source_cap: int = 4
    snippet_chars: int = 400


class DatabaseConfig(BaseModel):
    # When empty, the db path is derived from ``Settings.home`` as
    # ``<home>/data.db``. Set this explicitly to override.
    path: str = ""


class LoggingConfig(BaseModel):
    level: str = "INFO"


class QueryLogConfig(BaseModel):
    """Local record of the questions put to BlackBook.

    Disabled means nothing is written at all; the table stays empty. The log is
    local (the SQLite file only) and never transmitted anywhere, but it does
    store the query text verbatim, so it is a deliberate opt-out rather than a
    forced feature.
    """

    enabled: bool = True
    # The log keeps the newest N entries and prunes older ones on insert, so it
    # is bounded rather than growing for the life of the install.
    max_entries: int = 5000


class DocumentsConfig(BaseModel):
    """Document Intelligence limits.

    ``roots`` is the complete filesystem allowlist for ``document_*`` MCP
    tools. Nothing outside it can be inspected, parsed or ingested.
    """

    roots: list[str] = Field(
        default_factory=lambda: [str(expand_path("~/.blackbook/documents"))]
    )
    max_file_bytes: int = 100 * 1024 * 1024
    max_pages: int = 2000
    workers: int = 2
    batch_size: int = 20
    timeout_seconds: int = 300
    cache_max_entries: int = 500
    mode: Literal["lightweight", "deep"] = "lightweight"
    enable_ocr: bool = False


class ServerConfig(BaseModel):
    """Network settings for the HTTP transport.

    Only consumed when the server is started with an HTTP transport
    (``blackbook serve --http``). The stdio transport ignores these.
    """

    host: str = "127.0.0.1"
    port: int = 8890
    # Path the JSON-RPC (streamable-http) endpoint is mounted at. Clients
    # connect to ``http://<host>:<port><path>``.
    path: str = "/mcp"
    # Optional bearer token guarding the HTTP transport. When set, requests
    # must carry ``Authorization: Bearer <token>`` or they get 401. Strongly
    # recommended whenever binding a non-loopback address.
    auth_token: str = ""
    # Refuse to start on a non-loopback address when no auth_token is set.
    # Flip to false only if you understand the exposure.
    require_auth_off_loopback: bool = True


def _default_sources() -> list[SourceConfig]:
    return [
        SourceConfig(
            id="hacktricks",
            name="HackTricks",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/HackTricks-wiki/hacktricks.git",
            ref="master",
        ),
        SourceConfig(
            id="0xdf",
            name="0xdf",
            enabled=True,
            type="website",
            authority="trusted",
            url="https://0xdf.gitlab.io/",
        ),
        SourceConfig(
            id="local_pdfs",
            name="Local PDFs",
            enabled=True,
            type="filesystem",
            authority="user",
            directory="~/knowledge/pdfs",
        ),
        # GitHub markdown sources (GithubMarkdownAdapter): repo + branch +
        # optional content subtree and published-site mapping, all config.
        SourceConfig(
            id="payloads",
            name="PayloadsAllTheThings",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/swisskyrepo/PayloadsAllTheThings.git",
            ref="master",
        ),
        SourceConfig(
            id="hacker_recipes",
            name="The Hacker Recipes",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/The-Hacker-Recipes/The-Hacker-Recipes.git",
            ref="main",
            content_root="docs",
            site_url="https://thehacker.recipes",
        ),
        SourceConfig(
            id="gtfobins",
            name="GTFOBins",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/GTFOBins/GTFOBins.github.io.git",
            ref="master",
            content_root="_gtfobins",
            site_url="https://gtfobins.github.io",
        ),
        # LOLBAS is YAML, not markdown: its own adapter over the same
        # tarball-fetching base.
        SourceConfig(
            id="lolbas",
            name="LOLBAS",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/LOLBAS-Project/LOLBAS.git",
            ref="master",
            site_url="https://lolbas-project.github.io",
        ),
        # MITRE ATT&CK STIX data (attack-pattern objects -> documents).
        SourceConfig(
            id="attack",
            name="MITRE ATT&CK",
            enabled=True,
            type="git",
            authority="official",
            url=(
                "https://raw.githubusercontent.com/mitre-attack/attack-stix-data/"
                "master/enterprise-attack/enterprise-attack.json"
            ),
            ref="master",
        ),
        # LOOBins: macOS binaries, YAML corpus (fills the macOS gap beside
        # LOLBAS/Windows and GTFOBins/Unix).
        SourceConfig(
            id="loobins",
            name="LOOBins",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/infosecB/LOOBins.git",
            ref="main",
            content_root="LOOBins",
            site_url="https://loobins.io",
        ),
        # WADComs: offensive Windows/AD command cheat sheets; the whole
        # payload lives in markdown front matter.
        SourceConfig(
            id="wadcoms",
            name="WADComs",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/WADComs/WADComs.github.io.git",
            ref="master",
            content_root="_wadcoms",
            site_url="https://wadcoms.github.io",
        ),
        # Internal All The Things: swisskyrepo's AD / internal-network
        # pentest cheat sheets (MkDocs, content under docs/).
        SourceConfig(
            id="internal_all_the_things",
            name="Internal All The Things",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/swisskyrepo/InternalAllTheThings.git",
            ref="main",
            content_root="docs",
            site_url="https://swisskyrepo.github.io/InternalAllTheThings",
        ),
        # Moamen Basel's HTB writeups collection (Jekyll/Just the Docs).
        # Full in-repo machine writeups, challenges and cheatsheets; the
        # 0xdf/IppSec link indexes duplicate other sources, and templates /
        # CONTRIBUTING / the GitHub landing README are repo plumbing, so all
        # are excluded. Every real page carries a Jekyll permalink, which the
        # adapter uses as its canonical citation URL.
        SourceConfig(
            id="htb_writeups",
            name="HTB Writeups (Moamen Basel)",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/momenbasel/htb-writeups.git",
            ref="main",
            site_url="https://www.moamenbasel.com/htb-writeups",
            exclude_glob=(
                "templates/**, 0xdf-htb-machines.md, ippsec-video-index.md, "
                "CONTRIBUTING.md, README.md"
            ),
        ),
        # Official web application testing methodology and verification.
        SourceConfig(
            id="owasp_wstg",
            name="OWASP Web Security Testing Guide",
            enabled=True,
            type="git",
            authority="official",
            url="https://github.com/OWASP/wstg.git",
            ref="master",
            content_root="document",
        ),
        SourceConfig(
            id="owasp_asvs",
            name="OWASP ASVS",
            enabled=True,
            type="git",
            authority="official",
            url="https://github.com/OWASP/ASVS.git",
            ref="master",
        ),
        SourceConfig(
            id="owasp_api_security",
            name="OWASP API Security Top 10",
            enabled=True,
            type="git",
            authority="official",
            url="https://github.com/OWASP/API-Security.git",
            ref="master",
        ),
        SourceConfig(
            id="bugbounty_cheatsheet",
            name="Bug Bounty Cheatsheet",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/EdOverflow/bugbounty-cheatsheet.git",
            ref="master",
        ),
        # Practical labs and public disclosure case studies. Scope each crawl
        # to the relevant path so navigation cannot expand the corpus widely.
        SourceConfig(
            id="portswigger",
            name="PortSwigger Web Security Academy",
            enabled=True,
            type="website",
            authority="trusted",
            url="https://portswigger.net/web-security",
            path_prefix="/web-security",
            max_files=500,
        ),
        SourceConfig(
            id="google_bug_hunters",
            name="Google Bug Hunters",
            enabled=True,
            type="rss",
            authority="trusted",
            url="https://bughunters.google.com/learn",
            feed_url="https://bughunters.google.com/feed/en",
            max_files=100,
        ),
        SourceConfig(
            id="bugcrowd_vrt",
            name="Bugcrowd Vulnerability Rating Taxonomy",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/bugcrowd/vulnerability-rating-taxonomy.git",
            ref="master",
        ),
        SourceConfig(
            id="github_security_lab",
            name="GitHub Security Lab Research",
            enabled=True,
            type="rss",
            authority="trusted",
            url="https://github.blog/tag/github-security-lab/",
            feed_url="https://github.blog/tag/github-security-lab/feed/",
            max_files=100,
        ),
        SourceConfig(
            id="hacker101",
            name="Hacker101 (HackerOne)",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/Hacker0x01/hacker101.git",
            ref="master",
            categories=["bug-bounty", "hackerone", "education"],
        ),
        SourceConfig(
            id="hackerone_reports_index",
            name="HackerOne Reports Index",
            enabled=True,
            type="git",
            authority="unknown",
            url="https://github.com/reddelexc/hackerone-reports.git",
            ref="master",
            categories=["bug-bounty", "hackerone", "report-index"],
        ),
        SourceConfig(
            id="hackerone_disclosed_reports",
            name="HackerOne Disclosed Reports",
            enabled=True,
            type="git",
            authority="unknown",
            url="https://github.com/ajaysenr/HackerOne-Disclosed-Reports.git",
            ref="main",
            content_root="reports",
            categories=["bug-bounty", "hackerone", "disclosed-report"],
        ),
        SourceConfig(
            id="hackerone_reports_metadata",
            name="HackerOne Reports Metadata",
            enabled=True,
            type="git",
            authority="unknown",
            url="https://github.com/aldaor/HackerOneReports.git",
            ref="master",
            include_glob="**/*.txt",
            categories=["bug-bounty", "hackerone", "report-metadata"],
        ),
        SourceConfig(
            id="hackerone_bug_bounty_reports",
            name="HackerOne Bug Bounty Reports",
            enabled=True,
            type="git",
            authority="unknown",
            url="https://github.com/codebygk/hackerone-bug-bounty-reports.git",
            ref="master",
            categories=["bug-bounty", "hackerone", "report-index"],
        ),
        SourceConfig(
            id="webhacklist",
            name="WebHackList",
            enabled=True,
            type="git",
            authority="trusted",
            url="https://github.com/irsdl/webhacklist.git",
            ref="master",
            include_glob="**/*.md",
            site_url="https://webhacklist.com",
            deduplicate_chunks=True,
            categories=["web-security", "research", "webhacklist"],
        ),
        # Community-authored pentest material published without a declared
        # license. Same posture as the report archives above: indexed locally
        # for research use and marked "unknown" authority so it never outranks
        # curated sources. Promote an entry to "trusted" once its provenance
        # and redistribution terms have been reviewed.
        #
        # highon.coffee is a Hugo blog: only /blog/* is content (the sitemap's
        # ~930 /services/* pages are marketing noise), and the URL must carry
        # the prefix itself or the crawl has no valid entry point.
        SourceConfig(
            id="highon_coffee",
            name="High on Coffee",
            enabled=True,
            type="website",
            authority="unknown",
            url="https://highon.coffee/blog",
            path_prefix="/blog",
            max_files=80,
            categories=["pentest", "blog"],
        ),
        # GitBook spaces. Their page bodies are client-rendered, so the generic
        # website crawl would index only sidebar chrome; the GitBook adapter
        # reads the space's llms.txt index and each page's markdown instead.
        SourceConfig(
            id="martian1337_notes",
            name="Martian Defense Notebook",
            enabled=True,
            type="gitbook",
            authority="unknown",
            url="https://martian1337.gitbook.io/notes",
            categories=["notes", "training"],
        ),
        # Read from the published book rather than the six2dez/pentest-book
        # repo: GitBook's slugs differ from the repo's file paths, so mapping
        # repo paths onto the site produces dead citation links.
        SourceConfig(
            id="pentest_book",
            name="Pentest Book (six2dez)",
            enabled=True,
            type="gitbook",
            authority="unknown",
            url="https://www.pentest-book.com",
            categories=["pentest", "methodology"],
        ),
        # Astro blog; the pyjail cheatsheet lives here. Only the blog content
        # collection is ingested, and site_url maps each post to its page.
        SourceConfig(
            id="shirajuki_blog",
            name="Shirajuki Notes",
            enabled=True,
            type="git",
            authority="unknown",
            url="https://github.com/Shirajuki/shirajuki.github.io.git",
            ref="master",
            content_root="src/content/blog",
            site_url="https://shirajuki.js.org/blog",
            categories=["python", "exploitation"],
        ),
        # Single-page GitHub Pages guide; its whole text is in index.html.
        SourceConfig(
            id="arcanum_devops",
            name="DevOps Attack Surface (Arcanum Sec)",
            enabled=True,
            type="website",
            authority="unknown",
            url="https://arcanum-sec.github.io/devops-attack-surface/",
            path_prefix="/devops-attack-surface",
            max_files=10,
            categories=["cloud", "devops", "attack-surface"],
        ),
        # Browsable decompilation of Windows kernel binaries: one index page
        # listing ~24k function names, each linking to a small page of Hex-Rays
        # pseudocode plus the functions that call it. There is no sitemap, feed
        # or robots.txt, so the index is the only discovery path -- a generic
        # website crawl bounded by max_files would capture just an alphabetical
        # slice of it.
        #
        # include_prefixes keeps the kernel API surface met in a debugger (the
        # Nt/Zw system-call layer and the Rtl/Io/Mm/Ob/Ps/Se/Cm/Ki subsystems)
        # and drops CRT, compiler and templated-name noise; it selects ~7.6k of
        # the 24.3k entries. max_files must exceed that selection, since the cap
        # is a truncation guard, not a selector.
        #
        # Decompiled proprietary Microsoft code hosted without a declared
        # license: indexed locally with unknown authority so it never outranks
        # curated sources, and the host is a personal server with no uptime
        # commitment, so citation links can rot.
        SourceConfig(
            id="nt_functions",
            name="Windows NT Kernel Functions (likeagod)",
            enabled=True,
            type="function_index",
            authority="unknown",
            url="https://likeagod.revers.engineering/nt/",
            include_prefixes=[
                "Nt",
                "Zw",
                "Rtl",
                "Io",
                "Mm",
                "Ob",
                "Ps",
                "Se",
                "Cm",
                "Ki",
            ],
            max_files=8000,
            categories=["windows", "kernel", "reverse-engineering", "nt-internals"],
        ),
    ]


class Settings(BaseSettings):
    """Top-level application settings."""

    model_config = SettingsConfigDict(
        env_prefix="BLACKBOOK_",
        env_nested_delimiter="__",
        extra="ignore",
    )

    home: Path = Field(default_factory=lambda: expand_path("~/.blackbook"))
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    embeddings: EmbeddingsConfig = Field(default_factory=EmbeddingsConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    query_log: QueryLogConfig = Field(default_factory=QueryLogConfig)
    documents: DocumentsConfig = Field(default_factory=DocumentsConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    sources: list[SourceConfig] = Field(default_factory=_default_sources)

    # ---- derived helpers -------------------------------------------------

    @property
    def db_path(self) -> Path:
        if self.database.path:
            return expand_path(self.database.path)
        return self.home / "data.db"

    @property
    def raw_dir(self) -> Path:
        """Directory where raw source checkouts/downloads live."""
        return self.home / "raw"

    def get_source(self, source_id: str) -> SourceConfig | None:
        for s in self.sources:
            if s.id == source_id:
                return s
        return None

    def enabled_sources(self) -> list[SourceConfig]:
        return [s for s in self.sources if s.enabled]

    def source_ids(self, requested: list[str] | None) -> list[str] | None:
        """Resolve a requested source filter to concrete source IDs.

        Returns ``None`` for "every enabled source" (no filter), or a list of
        matching IDs. Unknown IDs are dropped so a typo can never *widen* the
        query beyond intent: if every requested ID is unknown the result is an
        empty list, which callers must treat as "search nothing" — never as
        "search everything".
        """
        enabled = {s.id for s in self.enabled_sources()}
        if not requested or requested == ["all"]:
            return None
        return [sid for sid in requested if sid in enabled]


def is_loopback_host(host: str) -> bool:
    """True when ``host`` binds a loopback-only interface.

    Accepts the obvious spellings (``127.0.0.1``, ``localhost``, ``::1``) and
    anything inside the loopback ranges; unparseable hostnames (e.g. a DNS
    name that resolves elsewhere) are conservatively treated as non-loopback.
    """
    h = (host or "").strip()
    if h.lower() in ("localhost", "::1", "ip6-localhost"):
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def load_config(config_path: str | Path | None = None) -> Settings:
    """Load settings, merging a YAML config file if present.

    Environment variables (``BLACKBOOK_*``) always win over the YAML file.
    """
    # Resolve which config file to read.
    env_cfg = os.environ.get("BLACKBOOK_CONFIG")
    if config_path is not None:
        cfg_path = expand_path(config_path)
    elif env_cfg:
        cfg_path = expand_path(env_cfg)
    else:
        cfg_path = expand_path("~/.blackbook/config.yaml")

    data: dict = {}
    if cfg_path.is_file():
        yaml = YAML(typ="safe", pure=True)
        loaded = yaml.load(cfg_path.read_text())
        if isinstance(loaded, dict):
            data = loaded

    # pydantic-settings reads env vars on top of the init kwargs we pass.
    settings = Settings(**data)
    # Ensure ~ expansion for home and any filesystem source directories.
    settings.home = expand_path(settings.home)
    for src in settings.sources:
        if src.directory:
            src.directory = str(expand_path(src.directory))
    settings.documents.roots = [
        str(expand_path(root)) for root in settings.documents.roots
    ]
    return settings


def ensure_dirs(settings: Settings) -> None:
    """Create the directories BlackBook needs at runtime."""
    settings.home.mkdir(parents=True, exist_ok=True)
    settings.raw_dir.mkdir(parents=True, exist_ok=True)
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    for root in settings.documents.roots:
        Path(root).expanduser().mkdir(parents=True, exist_ok=True)
