"""BlackBook MCP server entrypoint.

Wires the FastMCP server over stdio and registers the knowledge tools. The
server is read-only with respect to external systems: it only reads from the
local SQLite knowledge base and the configured knowledge directories.

Run directly (``python -m blackbook.server``) or via the CLI
(``blackbook serve``).
"""

from __future__ import annotations

import logging

from anyio import to_thread
from mcp.server.fastmcp import FastMCP

from blackbook.config import ensure_dirs, load_config
from blackbook.document_intelligence.mcp_tools import DocumentTools
from blackbook.mcp import prompts, resources
from blackbook.mcp.document_schemas import (
    DocumentCompareInput,
    DocumentCompareOutput,
    DocumentIngestInput,
    DocumentIngestOutput,
    DocumentInspectInput,
    DocumentInspectOutput,
    DocumentPageReadInput,
    DocumentPageReadOutput,
    DocumentParseInput,
    DocumentParseOutput,
    DocumentQualityInput,
    DocumentQualityOutput,
    DocumentReprocessInput,
    DocumentStatusInput,
    DocumentStatusOutput,
)
from blackbook.mcp.schemas import (
    CaseSearchInput,
    CaseSearchOutput,
    ContextInput,
    ContextOutput,
    FindingReviewInput,
    FindingReviewOutput,
    GetSourceInput,
    GraphTraversalInput,
    GraphTraversalOutput,
    HuntPlanInput,
    HuntPlanOutput,
    KnowledgeCompareInput,
    KnowledgeCompareOutput,
    KnowledgeSourceInput,
    KnowledgeSourcesOutput,
    ReportDraftInput,
    ReportDraftOutput,
    ResearchInput,
    ResearchOutput,
    SearchInput,
    SearchOutput,
    SourceOutput,
    TechniqueInput,
    TechniqueOutput,
)
from blackbook.mcp.tools import KnowledgeTools
from blackbook.storage.database import Database

log = logging.getLogger(__name__)


def build_server(settings=None, db: Database | None = None) -> FastMCP:
    """Construct the FastMCP server with all tools registered.

    Accepts optional pre-built ``settings``/``db`` so tests can inject an
    isolated database instead of touching the real one.
    """
    settings = settings or load_config()
    ensure_dirs(settings)
    db = db or Database(settings.db_path)
    tools = KnowledgeTools(db, settings)
    doc_tools = DocumentTools(db, settings)

    mcp = FastMCP(
        name="blackbook",
        instructions=(
            "BlackBook is a source-grounded cybersecurity and bug bounty knowledge server. "
            "Use knowledge_search to find documented techniques and similar cases, "
            "knowledge_technique for a structured, graph-enriched dossier on a "
            "technique, knowledge_case_search to find similar hands-on writeups, "
            "knowledge_research to turn a free-text observation into a "
            "source-grounded research packet (detected signals, technique briefs, "
            "cited references and related cases), knowledge_graph to walk the graph "
            "outward from an entity, and knowledge_source to retrieve "
            "exact supporting excerpts. Use knowledge_context to keep local "
            "investigation state — create a case and record observations, "
            "knowledge_hunt_plan for a cited, non-executing validation plan, "
            "knowledge_finding_review to check evidence gaps, knowledge_report_draft "
            "to draft from a local case, knowledge_sources to inspect corpus status, "
            "and knowledge_compare to compare independent source views. "
            "findings, and hypotheses as you work. Every knowledge result carries "
            "verifiable provenance. Read the blackbook:// resources (sources, "
            "corpus, vocabulary, cases) for local state without spending a tool "
            "call, and the triage_observation, explain_technique, review_finding "
            "and draft_report prompts for framings that cite what the tools "
            "return. Use document_inspect/document_parse/document_ingest and the "
            "other document_* tools to work with local documents; their paths are "
            "restricted to the configured document roots. BlackBook never executes "
            "commands or touches remote systems."
        ),
        host=settings.server.host,
        port=settings.server.port,
        streamable_http_path=settings.server.path,
    )

    # HTTP convenience routes. These are only reachable when the server runs
    # under an HTTP transport (``--http``); they are inert under stdio. The MCP
    # endpoint itself (``settings.server.path``, default ``/mcp``) is owned by
    # the streamable-http transport and is a machine interface: a bare browser
    # ``GET /mcp`` (no ``Accept: text/event-stream``) correctly gets 406, which
    # looks alarming in the logs. So we give humans real places to land — a root
    # page and ``/health`` — and silence the browser's favicon probe.
    from starlette.requests import Request
    from starlette.responses import HTMLResponse, JSONResponse, Response

    def _health_payload() -> dict:
        from blackbook import __version__

        payload: dict = {
            "status": "ok",
            "service": "blackbook",
            "version": __version__,
            "transport": "streamable-http",
            "mcp_endpoint": settings.server.path,
        }
        try:
            # Cached: this is polled on a timer and nobody acts on the exact
            # chunk count. See Database.counts_cached().
            payload["corpus"] = db.counts_cached()
        except Exception:  # pragma: no cover - health must never crash
            payload["corpus"] = None
        return payload

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_request: Request) -> JSONResponse:
        payload = _health_payload()
        payload["tools"] = [t.name for t in await mcp.list_tools()]
        # The whole observable surface, not just the tools: an operator checking
        # a running server wants to see what it exposes without reading source.
        payload["resources"] = [str(r.uri) for r in await mcp.list_resources()]
        payload["resource_templates"] = [
            t.uriTemplate for t in await mcp.list_resource_templates()
        ]
        payload["prompts"] = [p.name for p in await mcp.list_prompts()]
        return JSONResponse(payload)

    @mcp.custom_route("/", methods=["GET"])
    async def index(_request: Request) -> HTMLResponse:
        # Friendly landing page so opening the base URL in a browser shows what
        # this is and where to go — rather than a blank 404. Never raises.
        from blackbook import __version__

        mcp_path = settings.server.path
        try:
            tools = [t.name for t in await mcp.list_tools()]
        except Exception:  # pragma: no cover - landing page must never crash
            tools = []
        try:
            c = db.counts_cached()  # cached: same reasoning as /health
            corpus = (
                f"{c['sources']} sources · {c['documents']} docs · "
                f"{c['chunks']} chunks · {c['entities']} entities · "
                f"{c['relationships']} relationships"
            )
        except Exception:  # pragma: no cover
            corpus = "unavailable"
        tool_items = "".join(f"<li><code>{t}</code></li>" for t in tools)
        try:
            resource_items = "".join(
                f"<li><code>{r.uri}</code></li>" for r in await mcp.list_resources()
            )
            resource_items += "".join(
                f"<li><code>{t.uriTemplate}</code></li>"
                for t in await mcp.list_resource_templates()
            )
            prompt_items = "".join(
                f"<li><code>{p.name}</code></li>" for p in await mcp.list_prompts()
            )
        except Exception:  # pragma: no cover - landing page must never crash
            resource_items = prompt_items = ""
        html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BlackBook MCP</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ font: 15px/1.6 system-ui, sans-serif; max-width: 46rem; margin: 3rem auto;
         padding: 0 1.25rem; }}
  h1 {{ margin: 0 0 .25rem; letter-spacing: .02em; }}
  .sub {{ opacity: .7; margin: 0 0 1.5rem; }}
  code {{ background: color-mix(in srgb, currentColor 12%, transparent);
          padding: .1em .4em; border-radius: .3em; }}
  .grid {{ display: grid; grid-template-columns: 8rem 1fr; gap: .4rem 1rem; margin: 1rem 0; }}
  .k {{ opacity: .6; }}
  .note {{ opacity: .75; border-left: 3px solid color-mix(in srgb, currentColor 30%, transparent);
           padding: .5rem .9rem; margin: 1.5rem 0; }}
  ul {{ columns: 2; margin: .5rem 0; }}
  a {{ color: inherit; }}
</style></head><body>
<h1>BlackBook MCP</h1>
<p class="sub">Source-grounded cybersecurity knowledge &amp; research · v{__version__}</p>
<div class="grid">
  <span class="k">MCP endpoint</span><span><code>{mcp_path}</code> · streamable-http (for MCP clients)</span>
  <span class="k">Health</span><span><a href="/health"><code>/health</code></a> · JSON status</span>
  <span class="k">Corpus</span><span>{corpus}</span>
</div>
<p><strong>Tools</strong></p>
<ul>{tool_items}</ul>
<p><strong>Resources</strong></p>
<ul>{resource_items}</ul>
<p><strong>Prompts</strong></p>
<ul>{prompt_items}</ul>
<div class="note">
  <code>{mcp_path}</code> is a machine endpoint — connect an MCP client to it, don't open it
  in a browser (a plain browser request returns <code>406 Not Acceptable</code> by design).
  To check the server from a browser, use <a href="/health">/health</a>.
</div>
</body></html>"""
        # The page embeds only config-derived values, but a CSP header keeps
        # it non-executable even if a future edit interpolates chunk text.
        return HTMLResponse(
            html,
            headers={
                "Content-Security-Policy": (
                    "default-src 'none'; style-src 'unsafe-inline'; "
                    "base-uri 'none'; frame-ancestors 'none'"
                ),
                "X-Content-Type-Options": "nosniff",
            },
        )

    @mcp.custom_route("/favicon.ico", methods=["GET"])
    async def favicon(_request: Request) -> Response:
        # Browsers auto-request this; answer 204 so it does not show as a 404.
        return Response(status_code=204)


    @mcp.tool(
        name="knowledge_search",
        description=(
            "Search the indexed cybersecurity and bug bounty knowledge corpus. "
            "Returns concise, ranked results with exact "
            "source references (chunk_id/doc_id/url/page/section) that can be "
            "resolved with knowledge_source. ``sources``, ``platform`` and "
            "``categories`` are hard filters: results only come from matching "
            "documents (platform/categories match the document's tags, e.g. "
            "windows/linux, htb, Easy/Insane). Read-only."
        ),
    )
    def knowledge_search(
        query: str,
        sources: list[str] | None = None,
        categories: list[str] | None = None,
        platform: str | None = None,
        techniques: list[str] | None = None,
        mode: str = "hybrid",
        limit: int = 8,
        detail: str = "standard",
    ) -> SearchOutput:
        inp = SearchInput(
            query=query,
            sources=sources,
            categories=categories,
            platform=platform,
            techniques=techniques,
            mode=mode,  # type: ignore[arg-type]
            limit=limit,
            detail=detail,  # type: ignore[arg-type]
        )
        return tools.knowledge_search(inp)

    @mcp.tool(
        name="knowledge_source",
        description=(
            "Retrieve the exact source excerpt for a reference returned by "
            "knowledge_search. Provide chunk_id for a precise chunk, or "
            "source+document (or title_contains) to read a document's sections. "
            "Returns the smallest useful excerpt with full provenance. Read-only."
        ),
    )
    def knowledge_source(
        chunk_id: int | None = None,
        doc_id: int | None = None,
        source: str | None = None,
        document: str | None = None,
        title_contains: str | None = None,
        section: str | None = None,
        max_excerpts: int = 5,
    ) -> SourceOutput:
        inp = GetSourceInput(
            chunk_id=chunk_id,
            doc_id=doc_id,
            source=source,
            document=document,
            title_contains=title_contains,
            section=section,
            max_excerpts=max_excerpts,
        )
        return tools.knowledge_source(inp)

    @mcp.tool(
        name="knowledge_technique",
        description=(
            "Assemble a source-grounded dossier for a technique. Returns which "
            "sources document it, which tools/services/writeups the knowledge "
            "graph associates with it (each edge carrying confidence and the "
            "document it was derived from), plus real, cited excerpts from the "
            "index. Works even before the graph is built — it always returns "
            "indexed references. Read-only; never fabricates a citation."
        ),
    )
    def knowledge_technique(
        technique: str,
        sources: list[str] | None = None,
        limit: int = 6,
    ) -> TechniqueOutput:
        inp = TechniqueInput(technique=technique, sources=sources, limit=limit)
        return tools.knowledge_technique(inp)

    @mcp.tool(
        name="knowledge_case_search",
        description=(
            "Find hands-on writeups and case studies similar to a situation "
            "(favouring practical, walkthrough-style material). Each hit carries "
            "full provenance and, when the graph is built, the techniques it "
            "demonstrates. ``sources`` and ``platform`` are hard filters "
            "(platform matches the document's OS tag, e.g. Windows); known "
            "techniques are resolved through the controlled vocabulary and "
            "bias results toward writeups that demonstrate them. Read-only."
        ),
    )
    def knowledge_case_search(
        query: str,
        sources: list[str] | None = None,
        platform: str | None = None,
        techniques: list[str] | None = None,
        limit: int = 6,
    ) -> CaseSearchOutput:
        inp = CaseSearchInput(
            query=query,
            sources=sources,
            platform=platform,
            techniques=techniques,
            limit=limit,
        )
        return tools.knowledge_case_search(inp)

    @mcp.tool(
        name="knowledge_research",
        description=(
            "Turn a free-text observation (e.g. a service banner, a foothold, a "
            "suspicious finding) into a source-grounded research packet: the "
            "controlled-vocabulary services/techniques/tools detected in the text, "
            "a short graph-backed brief per technique (which sources document it), "
            "real cited references from the index, and related hands-on cases. "
            "Every item is either vocabulary-derived or a resolvable citation — "
            "nothing is synthesised or fabricated. Read-only."
        ),
    )
    def knowledge_research(
        observation: str,
        sources: list[str] | None = None,
        platform: str | None = None,
        techniques: list[str] | None = None,
        limit: int = 6,
        include_cases: bool = True,
    ) -> ResearchOutput:
        inp = ResearchInput(
            observation=observation,
            sources=sources,
            platform=platform,
            techniques=techniques,
            limit=limit,
            include_cases=include_cases,
        )
        return tools.knowledge_research(inp)

    @mcp.tool(
        name="knowledge_graph",
        description=(
            "Traverse the knowledge graph outward from one entity (technique, tool, "
            "service, os, writeup or source), up to 3 hops, following any predicate "
            "in either direction. Returns the reached entities and the evidence-linked "
            "edges between them. Resolution is exact-match: a near miss returns "
            "candidate names instead of guessing. Bounds on the walk are reported as "
            "truncation rather than applied silently. Read-only."
        ),
    )
    def knowledge_graph(
        entity: str,
        entity_type: str | None = None,
        depth: int = 1,
        direction: str = "both",
        predicates: list[str] | None = None,
        limit: int = 25,
        max_nodes: int = 60,
    ) -> GraphTraversalOutput:
        return tools.knowledge_graph(GraphTraversalInput(
            entity=entity,
            entity_type=entity_type,  # type: ignore[arg-type]
            depth=depth,
            direction=direction,  # type: ignore[arg-type]
            predicates=predicates,
            limit=limit,
            max_nodes=max_nodes,
        ))

    @mcp.tool(
        name="knowledge_hunt_plan",
        description=(
            "Build a source-grounded bug bounty validation plan from an observation. "
            "Returns detected signals, bounded hypotheses, validation focus, and "
            "real citations. It never scans, executes commands, or contacts a target."
        ),
    )
    def knowledge_hunt_plan(
        observation: str,
        target: str = "",
        platform: str | None = None,
        sources: list[str] | None = None,
        techniques: list[str] | None = None,
        limit: int = 6,
    ) -> HuntPlanOutput:
        return tools.knowledge_hunt_plan(HuntPlanInput(
            observation=observation,
            target=target,
            platform=platform,
            sources=sources,
            techniques=techniques,
            limit=limit,
        ))

    @mcp.tool(
        name="knowledge_finding_review",
        description=(
            "Review a suspected bug bounty finding against indexed guidance and an "
            "optional local case. Returns evidence status, missing proof, citations, "
            "and severity guidance without declaring an unproven finding valid."
        ),
    )
    def knowledge_finding_review(
        finding: str,
        case: str | None = None,
        sources: list[str] | None = None,
        platform: str | None = None,
        limit: int = 6,
    ) -> FindingReviewOutput:
        return tools.knowledge_finding_review(FindingReviewInput(
            finding=finding,
            case=case,
            sources=sources,
            platform=platform,
            limit=limit,
        ))

    @mcp.tool(
        name="knowledge_report_draft",
        description=(
            "Create a cautious bug bounty report draft from a local knowledge_context "
            "case. It includes recorded observations, reproducibility prompts, cited "
            "guidance, and explicit warnings when evidence or confirmation is missing."
        ),
    )
    def knowledge_report_draft(
        case: str,
        sources: list[str] | None = None,
        limit: int = 8,
    ) -> ReportDraftOutput:
        return tools.knowledge_report_draft(ReportDraftInput(
            case=case, sources=sources, limit=limit
        ))

    @mcp.tool(
        name="knowledge_sources",
        description=(
            "List configured knowledge sources and their actual indexed document and "
            "chunk counts. Use this before research to choose sources; read-only."
        ),
    )
    def knowledge_sources(source: str | None = None) -> KnowledgeSourcesOutput:
        return tools.knowledge_sources(KnowledgeSourceInput(source=source))

    @mcp.tool(
        name="knowledge_compare",
        description=(
            "Compare independently retrieved evidence for a topic across at least two "
            "selected sources. Returns per-source citations and mechanically computed "
            "lexical overlap; it does not claim that overlap proves agreement."
        ),
    )
    def knowledge_compare(
        topic: str,
        sources: list[str],
        platform: str | None = None,
        limit: int = 4,
    ) -> KnowledgeCompareOutput:
        return tools.knowledge_compare(KnowledgeCompareInput(
            topic=topic, sources=sources, platform=platform, limit=limit
        ))

    @mcp.tool(
        name="knowledge_context",
        description=(
            "Manage local investigation state. Actions: 'create' a case by name "
            "(optional target/platform/meta); 'add' an observation/finding/"
            "hypothesis/technique/note to a case; 'update_observation' to set an "
            "observation's status (open/tested/confirmed/refuted/resolved); 'get' a "
            "case's full state; 'list' all cases; 'export' a case as Markdown "
            "(returned in-band — the server never writes files; use 'blackbook "
            "case export' for that). Reads and writes only the local, "
            "user-authored case layer in the knowledge base — it never executes "
            "anything or touches remote systems. There is no delete action."
        ),
    )
    def knowledge_context(
        action: str,
        case: str | None = None,
        target: str = "",
        platform: str = "",
        kind: str = "observation",
        text: str | None = None,
        obs_id: int | None = None,
        status: str | None = None,
        meta: dict | None = None,
    ) -> ContextOutput:
        inp = ContextInput(
            action=action,  # type: ignore[arg-type]
            case=case,
            target=target,
            platform=platform,
            kind=kind,  # type: ignore[arg-type]
            text=text,
            obs_id=obs_id,
            status=status,  # type: ignore[arg-type]
            meta=meta,
        )
        return tools.knowledge_context(inp)

    # -- document intelligence ---------------------------------------------
    #
    # These read local files, never external targets, and every path is
    # validated against settings.documents.roots before a parser sees it.
    # All calls are offloaded to a worker thread so parsing cannot stall the
    # MCP event loop.

    @mcp.tool(
        name="document_inspect",
        description=(
            "Validate a local document path and report its format, size, sha256, "
            "and the parser that would handle it — without extracting content. "
            "The path must be inside the configured document roots. Read-only."
        ),
    )
    async def document_inspect(path: str) -> DocumentInspectOutput:
        return (
            await to_thread.run_sync(
                doc_tools.document_inspect, DocumentInspectInput(path=path)
            )
        )

    @mcp.tool(
        name="document_parse",
        description=(
            "Extract a local document into structured pages, headings, tables, "
            "form fields and provenance, and return an extraction-quality report. "
            "Nothing is indexed. Paths are restricted to the document roots."
        ),
    )
    async def document_parse(
        path: str,
        mode: str = "lightweight",
        parser: str = "",
        max_blocks: int = 50,
    ) -> DocumentParseOutput:
        return (
            await to_thread.run_sync(
                doc_tools.document_parse,
                DocumentParseInput(
                    path=path, mode=mode, parser=parser, max_blocks=max_blocks
                ),
            )
        )

    @mcp.tool(
        name="document_ingest",
        description=(
            "Parse a local document and index it through BlackBook's existing "
            "storage (documents, chunks, FTS5, embeddings, citations). Failed "
            "quality checks are not indexed. Set background=true for a job id."
        ),
    )
    async def document_ingest(
        path: str,
        force: bool = False,
        mode: str = "lightweight",
        parser: str = "",
        background: bool = False,
    ) -> DocumentIngestOutput:
        return (
            await to_thread.run_sync(
                doc_tools.document_ingest,
                DocumentIngestInput(
                    path=path,
                    force=force,
                    mode=mode,
                    parser=parser,
                    background=background,
                ),
            )
        )

    @mcp.tool(
        name="document_reprocess",
        description=(
            "Force re-extraction of an already indexed document (by path or "
            "doc_id), optionally with a different parser, replacing its chunks "
            "atomically. Use after a quality warning or to compare parsers."
        ),
    )
    async def document_reprocess(
        path: str = "",
        doc_id: int | None = None,
        parser: str = "",
        mode: str = "lightweight",
        background: bool = False,
    ) -> DocumentIngestOutput:
        return (
            await to_thread.run_sync(
                doc_tools.document_reprocess,
                DocumentReprocessInput(
                    path=path,
                    doc_id=doc_id,
                    parser=parser,
                    mode=mode,
                    background=background,
                ),
            )
        )

    @mcp.tool(
        name="document_status",
        description=(
            "Report a background document job by job_id, or an indexed document's "
            "stored extraction and quality state by doc_id."
        ),
    )
    async def document_status(job_id: str = "", doc_id: int | None = None) -> DocumentStatusOutput:
        return (
            await to_thread.run_sync(
                doc_tools.document_status,
                DocumentStatusInput(job_id=job_id, doc_id=doc_id),
            )
        )

    @mcp.tool(
        name="document_quality",
        description=(
            "Return the deterministic extraction-quality report (status, issues, "
            "page/text/table coverage) for an indexed doc_id or a local path."
        ),
    )
    async def document_quality(path: str = "", doc_id: int | None = None) -> DocumentQualityOutput:
        return (
            await to_thread.run_sync(
                doc_tools.document_quality,
                DocumentQualityInput(path=path, doc_id=doc_id),
            )
        )

    @mcp.tool(
        name="document_page_read",
        description=(
            "Read one page of a parsed document with its blocks and exact page "
            "number. Office formats use their logical page anchor (sheet/slide). "
            "Read-only."
        ),
    )
    async def document_page_read(
        path: str = "", doc_id: int | None = None, page: int = 1
    ) -> DocumentPageReadOutput:
        return (
            await to_thread.run_sync(
                doc_tools.document_page_read,
                DocumentPageReadInput(path=path, doc_id=doc_id, page=page),
            )
        )

    @mcp.tool(
        name="document_compare",
        description=(
            "Compare the extraction of two local documents: page/text/heading/"
            "table counts, quality status, and text similarity. Nothing is "
            "indexed; both paths must be inside the document roots."
        ),
    )
    async def document_compare(path_a: str, path_b: str) -> DocumentCompareOutput:
        return (
            await to_thread.run_sync(
                doc_tools.document_compare,
                DocumentCompareInput(path_a=path_a, path_b=path_b),
            )
        )

    # -- resources ---------------------------------------------------------
    #
    # Read-only views of local state, so an agent can see what the corpus holds
    # without spending a tool call on it. Every body is produced by a function
    # in mcp/resources.py, which is testable without the protocol.

    @mcp.resource(
        "blackbook://sources",
        name="sources",
        description=(
            "Configured sources with their index counts and freshness (when each "
            "was last pulled, and at which revision). The same payload as the "
            "knowledge_sources tool."
        ),
        mime_type="application/json",
    )
    def sources_resource() -> str:
        return resources.sources_json(db, settings)

    @mcp.resource(
        "blackbook://corpus",
        name="corpus",
        description=(
            "Corpus counts: sources, documents, chunks, embeddings, graph "
            "entities and relationships, cases, and query-log totals."
        ),
        mime_type="application/json",
    )
    def corpus_resource() -> str:
        return resources.corpus_json(db)

    @mcp.resource(
        "blackbook://vocabulary",
        name="vocabulary",
        description=(
            "The controlled vocabulary: service, technique and tool terms, the "
            "ATT&CK id each technique maps to, and the aliases the filters "
            "resolve. Read this to use a spelling the index will match."
        ),
        mime_type="application/json",
    )
    def vocabulary_resource() -> str:
        return resources.vocabulary_json()

    @mcp.resource(
        "blackbook://cases",
        name="cases",
        description="Local investigation cases: name, target, platform, observation count.",
        mime_type="application/json",
    )
    def cases_resource() -> str:
        return resources.cases_json(db)

    @mcp.resource(
        "blackbook://case/{name}",
        name="case",
        description="One local case rendered as portable Markdown, ready to paste or commit.",
        mime_type="text/markdown",
    )
    def case_resource(name: str) -> str:
        return resources.case_markdown(db, name)

    # -- prompts -----------------------------------------------------------
    #
    # Framings for the questions this corpus can answer. Each one routes the
    # agent through the tools and asks it to cite, so a prompt cannot produce an
    # answer the sources do not support.

    @mcp.prompt(
        name="triage_observation",
        description=(
            "Turn a raw observation into a source-grounded triage starting "
            "point: detected signals, mapped techniques, similar writeups, and "
            "bounded validation hypotheses."
        ),
    )
    def triage_observation_prompt(observation: str, target: str = "") -> str:
        return prompts.triage_observation(observation, target)

    @mcp.prompt(
        name="explain_technique",
        description=(
            "Explain a technique strictly from what the indexed sources "
            "document, naming the parts the corpus is thin on."
        ),
    )
    def explain_technique_prompt(technique: str, platform: str = "") -> str:
        return prompts.explain_technique(technique, platform)

    @mcp.prompt(
        name="review_finding",
        description=(
            "Review a suspected finding for evidence gaps before it is "
            "reported, and say plainly whether it is one yet."
        ),
    )
    def review_finding_prompt(finding: str) -> str:
        return prompts.review_finding(finding)

    @mcp.prompt(
        name="draft_report",
        description=(
            "Draft a cautious report from a local case, keeping the warnings "
            "where evidence is missing."
        ),
    )
    def draft_report_prompt(case: str) -> str:
        return prompts.draft_report(case)

    return mcp


def run_http(server: FastMCP, settings) -> None:
    """Run the server over HTTP with auth and bind-safety applied.

    Builds the Starlette app FastMCP would have built, wraps it in the
    bearer-token middleware when ``server.auth_token`` is configured, and
    runs uvicorn directly. This is the only sanctioned way to start the HTTP
    transport — it guarantees ``enforce_bind_safety`` runs before the socket
    is opened.
    """
    import uvicorn

    from blackbook.mcp.auth import enforce_bind_safety, wrap_http_app

    warning = enforce_bind_safety(settings)
    if warning:
        log.warning("%s", warning)
        import sys

        print(warning, file=sys.stderr)

    app = server.streamable_http_app()
    app = wrap_http_app(app, settings)

    token = (settings.server.auth_token or "").strip()
    if token:
        log.info("HTTP transport: bearer-token auth enabled")

    config = uvicorn.Config(
        app,
        host=settings.server.host,
        port=settings.server.port,
        log_level="info",
    )
    uvicorn.Server(config).run()


def main() -> None:
    # Build settings + db first so the banner can report live corpus/graph
    # stats, then hand them to the server so nothing is opened twice. All
    # chrome (banner + logs) goes to stderr — stdout is the JSON-RPC stream.
    #
    # Transport defaults to stdio (how Claude Code / Cursor spawn the server).
    # Set BLACKBOOK_TRANSPORT=streamable-http (or sse) to run as a network
    # server reachable over a URL + port; the CLI ``serve --http`` does this.
    import os

    from blackbook import ui

    settings = load_config()
    ensure_dirs(settings)
    ui.configure_logging()

    transport = os.environ.get("BLACKBOOK_TRANSPORT", "stdio").strip() or "stdio"
    db = Database(settings.db_path)
    server = build_server(settings, db)

    if transport in ("streamable-http", "sse"):
        endpoint = f"http://{settings.server.host}:{settings.server.port}"
        ui.print_banner(db=db, transport=f"{transport} · {endpoint}{settings.server.path}")
        run_http(server, settings)
    else:
        ui.print_banner(db=db, transport="stdio")
        server.run(transport="stdio")


if __name__ == "__main__":
    main()
