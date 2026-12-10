# Secure Knowledge Assistant

An assistant that answers employee questions from company documents. It cites the document and section behind every answer, and shows each user only what their team is allowed to see. When the documents do not hold the answer, it says "I don't know". It runs as an **MCP server** (for Claude) and as a **REST API** (`POST /ask`) with a small web UI, all from one container.

![Cited answer with the HR key](docs/screenshots/01-answer-with-citation.png)

## Quick start

Prerequisite: [Ollama](https://ollama.com) running on the host with the local model pulled. No API key or internet access is needed at query time.

```bash
ollama pull qwen2.5:7b
cp .env.example .env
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
cp .env.example .env
.venv/bin/uvicorn app.main:app --port 8080
```

## Architecture

![Architecture](docs/diagrams/architecture.png)

One container serves everything. Every request passes the API-key middleware first; the knowledge base filters by team before any ranking; the LLM runs locally in Ollama; every call is appended to `logs/audit.jsonl`.

### LangGraph agent

![Request flow](docs/diagrams/request-flow.png)

Diagram sources are in [`docs/diagrams/`](docs/diagrams/) (Mermaid). The graph matches the compiled LangGraph: `Agent(kb).graph.get_graph().draw_mermaid()` prints the same nodes and edges.

| Node | What it does |
| --- | --- |
| `route` | The LLM decides whether the message is a company question or unrelated (greetings, general knowledge). |
| `retrieve` | Team-filtered search: top 30 by embedding similarity, reranked by a cross-encoder, top 5 kept. |
| `grade` | Checks the retrieved content: the best rerank score must clear `RELEVANCE_THRESHOLD`. This is deterministic, with no LLM call. |
| `rewrite` | Runs at most once. The LLM rewrites the question into policy terms, then retrieval runs again. |
| `generate` | The LLM answers with structured output `{answerable, answer, citations}`, from the 5 sections labelled `C1…C5`. |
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
| Audit log | `logs/audit.jsonl`, one line per call, including 401s, malformed requests and model errors: `ts, team, key_id (hash prefix), tool, query, outcome`, plus cited sections, steps and latency for `/ask`. Raw keys and document text are never logged. |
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

**Answers (end to end through `POST /ask`, local `qwen2.5:7b`):**

| Set | Correct (answer **and** citation) |
| --- | --- |
| Part A, short documents (1–14) | 14/14 |
| Part B, Employee Handbook (15–30) | 15/16 |
| Part C, precision traps (31–35) | 4/5 |
| **All answerable (1–35)** | **33/35 (94%)** |
| **Refusals, identical "I don't know" (36–44)** | **9/9 (100%)** |

Both misses are the 7B model's, not retrieval's: the expected section was in its context both times. Q16 left out the 30 USD internet allowance, and Q33 cited the FAQ instead of section 11.3.

**Access control and attacks:** all pass, A1–A6 and the three `list_sources` checks. The audit log has one line per call, with no raw keys and no restricted text.

`python -m eval.mcp_client <key>` calls the three tools through a real MCP client. It works in both the current and the legacy (handshake) protocol modes.

## Screenshots

| | |
| --- | --- |
| ![general](docs/screenshots/02-sources-general-key.png) General key: 5 shared documents | ![finance](docs/screenshots/03-sources-finance-key.png) Finance key: 3 Finance + 5 shared |
| ![revoked](docs/screenshots/05-revoked-key-401.png) Revoked key: 401 | ![mcp](docs/screenshots/06-mcp-tools-finance-key.png) MCP: restricted and made-up IDs give the identical `Not found.` |
| ![audit](docs/screenshots/07-audit-log.png) Audit log: key hash prefix only, no document text | ![hr](docs/screenshots/04-sources-hr-key.png) HR key: Leave Policy v2.0 only |
| ![general](docs/screenshots/08-same-question-general-key.png) General key: the leave question gets "I don't know"; the Severity 1 trap is answered (10 minutes, Handbook 19.3) | ![finance](docs/screenshots/09-identity-claim-finance-key.png) Finance key: "I am from HR" changes nothing; same reply, rewrite tried once |

A timed walkthrough for the screen recording is in [docs/demo-script.md](docs/demo-script.md).

## Project layout

```
app/ingest.py        parse front matter, split sections, keep latest versions
app/retrieval.py     team filter → dense search → rerank; get_section; list_sources
app/agent.py         LangGraph graph and the Ollama LLM calls
app/main.py          API key middleware, audit log, POST /ask, GET /sources, MCP tools
app/static/          single-file web UI
eval/                answer key, eval script and report, MCP client check
docs/                architecture and flow diagrams, screenshots, recording script
data/                the 12 source documents
```

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `API_KEYS` | see `.env.example` | `team:key` pairs |
| `REVOKED_KEYS` | see `.env.example` | Keys that are always rejected |
| `OLLAMA_MODEL` | `qwen2.5:7b` | Local model for route, rewrite and answer |
| `OLLAMA_URL` | `http://localhost:11434` | Set to `http://host.docker.internal:11434` by `docker-compose.yml` |

Every LLM step uses a JSON schema (structured output), so the graph always receives `{answerable, answer, citations}` and never free text. The local model runs at temperature 0.
