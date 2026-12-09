# QueryMind AI

A production-style **RAG (Retrieval-Augmented Generation) system**: a FastAPI backend plus a Streamlit web UI. Upload PDFs, Word documents or web pages, then ask questions and get streamed answers grounded in those documents, with checked inline citations like `[1]`, `[2]`.

---

## Features

- **Document ingestion**: PDF (PyMuPDF), DOCX (python-docx) and URLs (trafilatura), processed in the background by an `arq` worker. Duplicate uploads are detected by content hash.
- **Three chunking strategies**
  - `fixed`: fixed token windows with overlap
  - `parent_child` (default): small child chunks are searched, and their larger parent chunk is sent to the LLM
  - `semantic`: splits where the topic changes, based on sentence-embedding distance
- **Hybrid search**: dense vectors (OpenAI `text-embedding-3-large`) plus sparse BM25 (FastEmbed), merged with Reciprocal Rank Fusion in Qdrant.
- **Reranking**: a cross-encoder (`BAAI/bge-reranker-v2-m3`) re-scores the top candidates.
- **Grounded generation**: Claude answers only from the retrieved sources. If no source is relevant enough, the app declines instead of guessing.
- **Citation verification**: a citation that points to a source that doesn't exist is removed. A citation whose source shares too few words with the sentence is marked unverified.
- **Streaming chat over SSE**, with conversation history stored in Postgres.
- **Semantic cache** in Redis, so near-duplicate questions skip the whole pipeline.
- **Evaluation**: RAGAS-style LLM-judge metrics (faithfulness, answer relevancy, context precision, context recall), written by hand without the `ragas` package.
- **Production basics**: API-key auth, per-IP rate limiting, structured logging (structlog), optional OpenTelemetry tracing, and liveness/readiness health checks.
- **Web UI** (Streamlit): chat with sources, document upload with live status, and an evaluation dashboard.
- **Zero-setup database**: tables, the Qdrant collection and the storage bucket are created automatically on first start.

## Architecture

```
                ┌──────────────┐   enqueue    ┌──────────────┐
  Client ──────▶│  FastAPI API │─────────────▶│  arq worker  │
   (SSE)        └──────┬───────┘   (Redis)    └──────┬───────┘
                       │                             │ parse → chunk → embed
       ┌───────────────┼──────────────┬──────────────┤
       ▼               ▼              ▼              ▼
   PostgreSQL       Qdrant          Redis       S3 storage
  docs, chunks,   dense + sparse   queue, cache,   raw files,
  chats, evals      vectors        rate limits    HTML snapshots
```

**Query flow:** embed query → hybrid search (top 30) → rerank (top 6) → expand to parent chunks → fit to token budget → Claude streams answer → verify citations → save and cache.

## Tech stack

| Layer | Tools |
|---|---|
| UI | Streamlit |
| API | FastAPI, Uvicorn, sse-starlette |
| LLM | Anthropic Claude (generation and eval judge) |
| Embeddings | OpenAI (dense), FastEmbed BM25 (sparse) |
| Reranker | sentence-transformers CrossEncoder |
| Vector DB | Qdrant |
| Database | PostgreSQL + SQLAlchemy 2 (async) |
| Queue / cache | Redis + arq |
| Object storage | Any S3-compatible store (SeaweedFS in Docker Compose) |
| Tooling | Python 3.11, uv |

## Project structure

```
app/
├── main.py              # FastAPI app, middleware, router registration
├── worker.py            # arq worker: document ingestion + eval runs
├── config.py            # all settings (env vars / .env)
├── api/routes/          # chat, documents, retrieve, context, eval, health
├── core/                # clients, auth, rate limit, cache, logging, storage
├── db/                  # async engine, session, table creation
├── models/              # SQLAlchemy ORM models
├── schemas/             # Pydantic request/response models
├── ingestion/           # parsers, chunking strategies, embedding providers
├── retrieval/           # hybrid search, parent expansion, context assembly
├── reranking/           # cross-encoder reranker
├── generation/          # prompt, LLM provider, chat pipeline, citation checks
├── evaluation/          # RAGAS-style metrics and runner
└── vectorstore/         # Qdrant collection setup and writes
ui/
├── streamlit_app.py     # entry point: sidebar, API settings, navigation
├── api.py               # HTTP client for the backend (incl. SSE parsing)
└── views/               # chat, documents, evaluation pages
```

## Getting started

### Prerequisites

- Docker
- An OpenAI API key (embeddings) and an Anthropic API key (answers)
- For running outside Docker: Python 3.11 and [uv](https://docs.astral.sh/uv/)

### Option A: everything in Docker (easiest)

```bash
cp .env.example .env          # then put your two API keys in .env
docker compose up --build
```

Open **http://localhost:8501** for the web UI. This also starts the API on http://localhost:8000 (interactive docs at `/docs`), the background worker, PostgreSQL, Qdrant, Redis and SeaweedFS (S3-compatible storage).

The first build is large because `sentence-transformers` installs PyTorch. The first chat downloads the `bge-reranker-v2-m3` model (about 2 GB), which is cached in a Docker volume after that.

### Option B: run the Python code on your machine

Start only the backing services in Docker:

```bash
docker compose up -d postgres qdrant redis storage
```

Create `.env` from `.env.example` and change the hostnames to `localhost`:

```env
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...

POSTGRES_HOST=localhost
QDRANT_HOST=localhost
REDIS_HOST=localhost
REDIS_PORT=6380
MINIO_ENDPOINT=localhost:8333
```

Then install and run:

```bash
uv sync

# API (http://localhost:8000, docs at /docs)
uv run uvicorn app.main:app --reload

# Background worker, in a second terminal
uv run arq app.worker.WorkerSettings

# Web UI (http://localhost:8501), in a third terminal
cd ui
pip install -r requirements.txt
streamlit run streamlit_app.py
```

On Windows, set `PYTHONIOENCODING=utf-8` before starting the worker. Otherwise arq's own log lines contain characters the console can't print, which shows harmless tracebacks.

### Check it's working

```bash
curl http://localhost:8000/health/ready
# {"status":"ready","checks":{"postgres":true,"qdrant":true,"redis":true,"storage":true}}
```

## Using the web UI

1. **Documents**: upload PDF or Word files, or add a web page. The status changes from *Waiting* to *Ready* on its own while the worker processes them. If one fails, expand it to see why.
2. **Chat**: ask questions. Answers stream in with numbered citations, and *Sources* shows which file and page each one came from. Use **Search in** to limit answers to one document, and **New chat** to start over.
3. **Evaluation**: add test questions with the answer you expect, then click **Run evaluation**. Each run is scored from 0 to 1 on faithfulness, answer relevancy, context precision and context recall, and you can open a run to see each answer.

The sidebar shows whether the API and each service are healthy. Under **API settings** you can point the UI at another server or enter an API key. You can also set these with the `QUERYMIND_API_URL` and `QUERYMIND_API_KEY` environment variables.

The UI only needs `streamlit` and `httpx` ([ui/requirements.txt](ui/requirements.txt)) and talks to the backend over HTTP. That means you can host it separately, for example on Streamlit Community Cloud, with `ui/streamlit_app.py` as the main file and `QUERYMIND_API_URL` set to your hosted API's address.

## Configuration

Every setting in [app/config.py](app/config.py) can be overridden by an environment variable with the same name in upper case. The most useful ones:

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | (empty) | Required |
| `POSTGRES_HOST` / `QDRANT_HOST` / `REDIS_HOST` | `postgres` / `qdrant` / `redis` | Docker Compose service names; use `localhost` outside Docker |
| `MINIO_ENDPOINT` | `storage:8333` | S3 endpoint. The `MINIO_*` names are historical; any S3-compatible store works. |
| `GENERATION_MODEL` | `claude-sonnet-4-6` | Claude model for answers and eval |
| `EMBEDDING_MODEL` / `EMBEDDING_DIMENSIONS` | `text-embedding-3-large` / `3072` | Dense embeddings |
| `DEFAULT_CHUNKING_STRATEGY` | `parent_child` | `fixed`, `parent_child` or `semantic` |
| `RERANK_CANDIDATE_POOL_SIZE` / `RERANK_FINAL_TOP_N` | `30` / `6` | Retrieval funnel sizes |
| `CONTEXT_MAX_TOKENS` | `3000` | Token budget for sources in the prompt |
| `RELEVANCE_SCORE_THRESHOLD` | `0.0` | Below this rerank score the app declines to answer. Tune it on your own data. |
| `SEMANTIC_CACHE_SIMILARITY_THRESHOLD` | `0.92` | Set to `1.0` to turn the cache off |
| `API_KEY` | (empty) | If set, every request must send an `X-API-Key` header |
| `RATE_LIMIT_PER_MINUTE` | `60` | Per client IP |
| `CORS_ORIGINS` | `http://localhost:5173,http://localhost:3000` | Comma-separated |
| `OTLP_ENDPOINT` | (empty) | e.g. `http://jaeger:4317` to turn tracing on |

## API overview

Full interactive docs are at `/docs` once the server is running.

| Method | Path | Description |
|---|---|---|
| `POST` | `/documents` | Upload a PDF/DOCX (multipart: `file`, optional `chunking_strategy`, `force`) |
| `POST` | `/documents/url` | Ingest a web page `{ "url": "..." }` |
| `GET` | `/documents` | List documents (`limit`, `offset`) |
| `GET` | `/documents/{id}` | Document status and details |
| `POST` | `/chat/stream` | Ask a question; returns an SSE stream |
| `GET` | `/chat/{conversation_id}` | Full conversation history |
| `POST` | `/retrieve` | Raw hybrid search results (for debugging) |
| `POST` | `/context` | Reranked and assembled context (for debugging) |
| `POST` / `GET` / `DELETE` | `/eval/questions` | Manage evaluation questions |
| `POST` / `GET` | `/eval/runs` | Start or list evaluation runs |
| `GET` | `/eval/runs/{id}` | Run results with per-question scores |
| `GET` | `/health/live`, `/health/ready` | Liveness / dependency readiness |

### Example

```bash
# Upload a document
curl -F "file=@handbook.pdf" http://localhost:8000/documents

# Ask a question (streams events)
curl -N -X POST http://localhost:8000/chat/stream \
  -H "Content-Type: application/json" \
  -d '{"query": "What is the refund policy?"}'
```

The chat stream sends these events: `token` (`{"text"}`), `citations` (`{"citations": [...]}`), `no_context` (`{"message"}`), and finally `done` (`{"message_id", "conversation_id"}`). If something fails, the stream sends `error` (`{"message"}`) instead. Send the `conversation_id` back in the next request to continue the conversation.

## Limitations and next steps

- **No migrations yet.** Tables are created on startup with `create_all`, which never changes an existing table. Add Alembic before changing the schema of a database that holds real data.
- **No automated tests yet.**
- **Shared rate limit for the UI.** Every request from the Streamlit UI comes from the same server IP, so all UI users share one `RATE_LIMIT_PER_MINUTE` budget. Raise it if several people use the UI at once.
- **Development-only storage auth.** SeaweedFS in `docker-compose.yml` accepts any access key. Configure S3 credentials before exposing it.
- **Relevance threshold.** `RELEVANCE_SCORE_THRESHOLD=0.0` is a starting point. Tune it on your own documents.

## License

No license has been chosen yet.
