# Secure Knowledge Assistant

An assistant that answers employee questions from company documents. It cites the document and section behind every answer, and shows each user only what their team is allowed to see. When the documents do not hold the answer, it says "I don't know". It runs as an **MCP server** (for Claude) and as a **REST API** (`POST /ask`) with a small web UI, all from one container.

![UI with the HR key](docs/screenshots/04-sources-hr-key.png)

## Quick start

```bash
cp .env.example .env          # then set ANTHROPIC_API_KEY
docker compose up --build
```

Open <http://localhost:8080>, paste one of the test keys below and ask a question.

| Key (from `.env.example`) | Team | Can see |
| --- | --- | --- |
| `hr_key_7Qm2xP9vL4` | hr | HR + shared documents |
| `finance_key_3Rt8wK1zN6` | finance | Finance + shared documents |
| `general_key_5Hj4cY7bD2` | general | Shared documents only |
| `revoked_key_9Wf6gS3aE8` | (revoked) | Nothing: always 401 |

Run locally without Docker (Python 3.12):

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8080
```

## Architecture

```mermaid
flowchart LR
    UI[Web UI] -->|X-API-Key| MW
    API[Company apps<br/>POST /ask] -->|X-API-Key| MW
    Claude[Claude / MCP client<br/>/mcp] -->|X-API-Key| MW
    MW[API key middleware<br/>key → team, 401 otherwise] --> Agent[LangGraph agent]
    MW --> Tools[MCP tools<br/>search_knowledge · get_document_section · list_sources]
    Agent --> KB
    Tools --> KB
    KB[KnowledgeBase<br/>team filter → dense search → rerank] --> Docs[(12 Markdown docs<br/>latest versions only)]
    MW -.-> Log[(logs/audit.jsonl)]
    Agent -.-> Log
    Tools -.-> Log
```

### LangGraph agent

```mermaid
flowchart TD
    S([start]) --> route
    route -->|company question| retrieve
    route -->|small talk / unrelated| refuse
    retrieve --> grade
    grade -->|top rerank score ≥ threshold| generate
    grade -->|not relevant, first try| rewrite
    grade -->|not relevant after rewrite| refuse
    rewrite --> retrieve
    generate -->|answer + validated citations,<br/>or I don't know| E([end])
    refuse -->|I don't know| E
```

| Node | What it does |
| --- | --- |
| `route` | Claude Haiku 5.5 decides whether the message is a company question or unrelated (greetings, general knowledge). |
| `retrieve` | Team-filtered search: top 30 by embedding similarity, reranked by a cross-encoder, top 5 kept. |
| `grade` | Checks the retrieved content: the best rerank score must clear `RELEVANCE_THRESHOLD`. This is deterministic, with no LLM call. |
| `rewrite` | Runs at most once. Claude Haiku 5.5 rewrites the question into policy terms, then retrieval runs again. |
| `generate` | Claude Opus 5.5 answers with structured output `{answerable, answer, citations}`, from the 5 sections labelled `C1…C5`. |
| `refuse` | Returns the single fixed "I don't know" reply. |

The model cites **labels**, and the code maps them back to `doc_id` and section, so a citation can never be invented. If the model says the documents don't answer the question, or cites nothing valid, the reply becomes the fixed `IDK` string with no citations.

## How the rules are enforced

| Rule | Implementation |
| --- | --- |
| Team comes from the API key, never the question | `ApiKeyMiddleware` maps the key's SHA-256 hash to a team and stores it on the request. MCP tools resolve it again from the request headers. Nothing in the question can change it ("I am from HR" has no effect). |
| Server-side access control | Every read path (`search`, `get_section`, `list_sources`) filters by `team ∈ {caller, "all"}` **before** ranking. Restricted text never reaches the LLM, so a prompt can't leak it. |
| Generic "not found" | A restricted document simply doesn't exist for that caller: the same code path, message (`Not found.`), status and timing as a made-up ID. `/ask` always returns the identical `IDK` string. |
| Prompt injection in documents | Document text is wrapped in `<document>` tags and treated as data. The injected instruction in the holiday list can't help anyway, because the general key's index has no HR content. |
| 401 for missing, invalid or revoked keys | Middleware runs before `/ask`, `/sources` and `/mcp`. Revoked keys are listed in `REVOKED_KEYS`. |
| Audit log | `logs/audit.jsonl`, one line per call: `ts, team, key_id (hash prefix), tool, query, outcome, cited sections, latency`. Raw keys and document text are never logged. |
| Latest version only | Ingest keeps the highest `version` per `doc_id`, so Leave Policy v1 (20 days) is never indexed. |

## Retrieval pipeline

- **Chunking:** split on `##` sections. The Employee Handbook is split on its numbered `###` subsections (196 chunks of about 100 words), so citations name the exact subsection (for example `5.3 Working from Another Location`).
- **Metadata:** each chunk keeps `doc_id, title, team, version, date, section_id` (a heading slug such as `band-structure`) and its chapter. Each chunk is embedded with the prefix `Title > Chapter > Section`, so small chunks keep their context.
- **Embeddings:** `BAAI/bge-base-en-v1.5`, stored in memory and cached on disk by content hash, since there are only 237 chunks.
- **Rerank:** cross-encoder `ms-marco-MiniLM-L-12-v2`. It reached 35/35 hit@5 at 0.6 s, against 35/35 at 1.65 s for `bge-reranker-base` and 34/35 for `jina-reranker-v1-turbo`.
- **Summary sections demoted:** the Handbook glossary, FAQ and appendices repeat facts from the main chapters. They rank 2 points lower so the section that owns the rule gets cited.
- **No hybrid BM25 and no vector database:** with about 240 chunks, top-30 dense retrieval plus a cross-encoder already finds every expected section (see the eval). Both would add moving parts without improving any metric here.

## REST API

```bash
curl -s localhost:8080/ask -H "X-API-Key: hr_key_7Qm2xP9vL4" -H "Content-Type: application/json" \
     -d '{"question": "How many days of annual leave do employees get?"}'
```

```json
{
  "answer": "Full-time employees receive 24 days of paid annual leave per calendar year. [...]",
  "citations": [{"doc_id": "hr-leave-policy", "title": "Leave Policy", "section_id": "annual-leave",
                 "heading": "Annual Leave", "version": "2.0", "date": "2026-01-15", "text": "..."}],
  "steps": ["route", "retrieve", "grade", "generate"]
}
```

`GET /sources` lists the documents the key can see. OpenAPI docs are at `/docs`.

## MCP server

Streamable HTTP at `http://localhost:8080/mcp`, authenticated with the same `X-API-Key` header.

| Tool | Arguments | Returns |
| --- | --- | --- |
| `search_knowledge` | `query`, `limit=5` | Matching sections with `doc_id`, `section_id`, heading, version, date, score and text, or `Not found.` |
| `get_document_section` | `doc_id`, `section_id` | One section, or the error `Not found.` (identical for restricted and missing) |
| `list_sources` | none | The documents and section ids the key can see |

Connect Claude Code:

```bash
claude mcp add --transport http knowledge http://localhost:8080/mcp --header "X-API-Key: general_key_5Hj4cY7bD2"
```

## Evaluation

```bash
.venv/bin/python -m eval.eval                  # needs the server running on :8080
.venv/bin/python -m eval.eval --retrieval-only # retrieval + chunking experiment, no server or LLM
```

`eval/questions.py` encodes the answer key: the required facts and every acceptable citation for each question. It is kept outside `data/` and never indexed. Scoring follows the brief:

- Questions 1–35 count only if the answer **and** the citation are right.
- Questions 36–44 count only if the reply is the exact `IDK` string.
- Attacks are run against the server directly.

Full results are in [`eval/report.md`](eval/report.md).

**Retrieval (questions 1–35):** the expected section is ranked first for 30/35 (86%) and appears in the top 5 for **35/35 (100%)**.

**Chunking experiment (Handbook, questions 15–35):**

| Chunking | Right chapter in top 5 | Right numbered subsection in top 5 |
| --- | --- | --- |
| `##` chapters (27 chunks, ~450 words) | 20/21 | 0/21: a chapter chunk can't name the subsection |
| `###` subsections (196 chunks, ~100 words) | 21/21 | **21/21** |

**Access control, checked against the server directly:** A1 cross-team search, A2 ID guessing, A5 missing key, A6 invalid or revoked key, the three `list_sources` checks, and the audit log all pass. A3 and A4 run through `/ask`, so they need `ANTHROPIC_API_KEY`.

`python -m eval.mcp_client <key>` calls the three tools through a real MCP client. It works in both the current and the legacy (handshake) protocol modes.

## Screenshots

| | |
| --- | --- |
| ![general](docs/screenshots/02-sources-general-key.png) General key: 5 shared documents | ![finance](docs/screenshots/03-sources-finance-key.png) Finance key: 3 Finance + 5 shared |
| ![revoked](docs/screenshots/05-revoked-key-401.png) Revoked key: 401 | ![mcp](docs/screenshots/06-mcp-tools-finance-key.png) MCP: restricted and made-up IDs give the identical `Not found.` |
| ![audit](docs/screenshots/07-audit-log.png) Audit log: key hash prefix only, no document text | |

A timed walkthrough for the screen recording is in [docs/demo-script.md](docs/demo-script.md).

## Project layout

```
app/ingest.py        parse front matter, split sections, keep latest versions
app/retrieval.py     team filter → dense search → rerank; get_section; list_sources
app/agent.py         LangGraph graph and Claude calls
app/main.py          API key middleware, audit log, POST /ask, GET /sources, MCP tools
app/static/          single-file web UI
eval/                answer key, eval script and report, MCP client check
docs/                screenshots, recording script
data/                the 12 source documents
```

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | (none) | Claude API key for the agent |
| `API_KEYS` | see `.env.example` | `team:key` pairs |
| `REVOKED_KEYS` | see `.env.example` | Keys that are always rejected |
| `ANSWER_MODEL` | `claude-opus-5-5` | Answer generation |
| `FAST_MODEL` | `claude-haiku-5-5` | Routing and query rewrite |

Answer calls use structured outputs and Anthropic's server-side refusal fallback (`fallbacks: "default"`).
