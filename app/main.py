"""HTTP entry point: POST /ask, GET /sources, MCP tools at /mcp, UI at /.

The caller's team always comes from the API key, checked once by ApiKeyMiddleware
for every protected path and resolved again inside each MCP tool.
"""

import hashlib
import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from mcp.server.mcpserver import Context, MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from starlette.datastructures import Headers  # noqa: E402

from app.agent import Agent  # noqa: E402
from app.retrieval import RELEVANCE_THRESHOLD, KnowledgeBase  # noqa: E402

NOT_FOUND = "Not found."
PROTECTED = ("/ask", "/sources", "/mcp")
STATIC = Path(__file__).parent / "static"
AUDIT_LOG = Path(os.getenv("AUDIT_LOG", "logs/audit.jsonl"))


# --- API keys ---------------------------------------------------------------

def _digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _load_keys() -> dict[str, str]:
    """API_KEYS="team:key,..."; REVOKED_KEYS="key,...". Only hashes are kept in memory."""
    keys = {}
    for item in filter(None, os.getenv("API_KEYS", "").split(",")):
        team, key = item.split(":", 1)
        keys[_digest(key.strip())] = team.strip()
    for key in filter(None, os.getenv("REVOKED_KEYS", "").split(",")):
        keys.pop(_digest(key.strip()), None)
    return keys


KEYS = _load_keys()


def authenticate(headers) -> tuple[str | None, str | None]:
    """Return (team, key_id). key_id is a short hash prefix, safe to log."""
    key = headers.get("x-api-key", "").strip()
    if not key:
        return None, None
    digest = _digest(key)
    return KEYS.get(digest), digest[:10]


# --- Audit log --------------------------------------------------------------

def audit(team, key_id, tool, query, outcome, **extra) -> None:
    """One JSON line per call. Never the raw key, never document text."""
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    record = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "team": team,
              "key_id": key_id, "tool": tool, "query": query, "outcome": outcome, **extra}
    with AUDIT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


class ApiKeyMiddleware:
    """Rejects protected requests without a valid key before any handler runs."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith(PROTECTED):
            team, key_id = authenticate(Headers(scope=scope))
            if team is None:
                audit(None, key_id, scope["path"].strip("/"), None, "unauthorized")
                response = JSONResponse({"detail": "Invalid or missing API key"}, status_code=401)
                return await response(scope, receive, send)
            scope.setdefault("state", {}).update(team=team, key_id=key_id)
        await self.app(scope, receive, send)


# --- Shared state -----------------------------------------------------------

kb: KnowledgeBase
agent: Agent


def _section_dict(section, score: float | None = None) -> dict:
    out = {"doc_id": section.doc_id, "title": section.title, "section_id": section.section_id,
           "heading": section.heading, "version": section.version, "date": section.date,
           "text": section.text}
    return out if score is None else {**out, "score": round(score, 2)}


# --- MCP server -------------------------------------------------------------

mcp = MCPServer(
    "secure-knowledge-assistant",
    instructions="Search company policies. Results are limited to documents your API key's team "
                 "may see. Cite doc_id and section heading when you use a result.",
)


def _caller(ctx: Context) -> tuple[str, str]:
    team, key_id = authenticate(ctx.headers or {})
    if team is None:  # the middleware already rejects these; second gate for safety
        raise ToolError("Unauthorized")
    return team, key_id


@mcp.tool()
def search_knowledge(query: str, ctx: Context, limit: int = 5) -> dict:
    """Search the documents your team may see. Returns the best matching sections."""
    team, key_id = _caller(ctx)
    hits = [h for h in kb.search(query, team, k=max(1, min(limit, 10))) if h.score >= RELEVANCE_THRESHOLD]
    audit(team, key_id, "search_knowledge", query, "ok" if hits else "not_found",
          results=[f"{h.section.doc_id}#{h.section.section_id}" for h in hits])
    if not hits:
        return {"results": [], "message": NOT_FOUND}
    return {"results": [_section_dict(h.section, h.score) for h in hits]}


@mcp.tool()
def get_document_section(doc_id: str, section_id: str, ctx: Context) -> dict:
    """Fetch one section by doc_id and section_id (as returned by search_knowledge or list_sources)."""
    team, key_id = _caller(ctx)
    section = kb.get_section(doc_id, section_id, team)
    audit(team, key_id, "get_document_section", f"{doc_id}#{section_id}", "ok" if section else "not_found")
    if section is None:  # restricted and missing look identical
        raise ToolError(NOT_FOUND)
    return _section_dict(section)


@mcp.tool()
def list_sources(ctx: Context) -> dict:
    """List the documents (latest versions) your team may see, with their section ids."""
    team, key_id = _caller(ctx)
    sources = kb.list_sources(team)
    audit(team, key_id, "list_sources", None, "ok", count=len(sources))
    return {"sources": sources}


mcp_app = mcp.streamable_http_app(stateless_http=True, json_response=True)


# --- REST API ---------------------------------------------------------------

@asynccontextmanager
async def lifespan(_: FastAPI):
    global kb, agent
    kb = KnowledgeBase(os.getenv("DATA_DIR", "data"), cache_dir=os.getenv("MODEL_CACHE", ".models"))
    agent = Agent(kb)
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Secure Knowledge Assistant", lifespan=lifespan)
app.add_middleware(ApiKeyMiddleware)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    """Malformed bodies are calls too: log them before returning the usual 422."""
    audit(request.state.team, request.state.key_id, request.url.path.strip("/"), None, "invalid_request")
    return JSONResponse({"detail": "Invalid request body"}, status_code=422)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class Citation(BaseModel):
    doc_id: str
    title: str
    section_id: str
    heading: str
    version: str
    date: str
    text: str


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation]
    steps: list[str]


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest, request: Request):
    team, key_id = request.state.team, request.state.key_id
    start = time.perf_counter()
    try:
        result = agent.ask(body.question, team)
    except Exception as exc:  # model unreachable or bad output: log it, return a clean 503
        audit(team, key_id, "ask", body.question, "error", error=type(exc).__name__)
        return JSONResponse({"detail": "The answer service is unavailable. Try again."}, status_code=503)
    audit(team, key_id, "ask", body.question, "answered" if result["citations"] else "refused",
          cited=[f"{c['doc_id']}#{c['section_id']}" for c in result["citations"]],
          steps=result["steps"], latency_ms=round((time.perf_counter() - start) * 1000))
    return result


@app.get("/sources")
def sources(request: Request):
    team, key_id = request.state.team, request.state.key_id
    docs = kb.list_sources(team)
    audit(team, key_id, "sources", None, "ok", count=len(docs))
    return {"team": team, "sources": docs}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/", mcp_app)  # serves /mcp; registered last so the routes above win
