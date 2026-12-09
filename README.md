# QueryMind AI

A production-style **RAG (Retrieval-Augmented Generation) backend** built with FastAPI. Upload PDFs, Word documents or web pages, then ask questions and get streamed answers grounded in those documents, with checked inline citations like `[1]`, `[2]`.

> **Status: work in progress.** The app does not start yet. See [Known issues](#known-issues) for what needs fixing first.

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

## Architecture

```
                ┌──────────────┐   enqueue    ┌──────────────┐
  Client ──────▶│  FastAPI API │─────────────▶│  arq worker  │
   (SSE)        └──────┬───────┘   (Redis)    └──────┬───────┘
                       │                             │ parse → chunk → embed
       ┌───────────────┼──────────────┬──────────────┤
       ▼               ▼              ▼              ▼
   PostgreSQL       Qdrant          Redis         MinIO (S3)
  docs, chunks,   dense + sparse   queue, cache,   raw files,
  chats, evals      vectors        rate limits    HTML snapshots
```

**Query flow:** embed query → hybrid search (top 30) → rerank (top 6) → expand to parent chunks → fit to token budget → Claude streams answer → verify citations → save and cache.

## Tech stack

| Layer | Tools |
|---|---|
| API | FastAPI, Uvicorn, sse-starlette |
| LLM | Anthropic Claude (generation and eval judge) |
| Embeddings | OpenAI (dense), FastEmbed BM25 (sparse) |
| Reranker | sentence-transformers CrossEncoder |
| Vector DB | Qdrant |
| Database | PostgreSQL + SQLAlchemy 2 (async) |
| Queue / cache | Redis + arq |
| Object storage | MinIO or any S3-compatible store |
| Tooling | Python 3.11, uv |

## Project structure

```
app/
├── main.py              # FastAPI app, middleware, router registration
├── worker.py            # arq worker: document ingestion + eval runs
├── config.py            # all settings (env vars / .env)
├── api/routes/          # chat, documents, retrieve, context, eval, health
├── core/                # clients, auth, rate limit, cache, logging, storage
├── db/                  # async engine and session
├── models/              # SQLAlchemy ORM models
├── schemas/             # Pydantic request/response models
├── ingestion/           # parsers, chunking strategies, embedding providers
├── retrieval/           # hybrid search, parent expansion, context assembly
├── reranking/           # cross-encoder reranker
├── generation/          # prompt, LLM provider, chat pipeline, citation checks
├── evaluation/          # RAGAS-style metrics and runner
└── vectorstore/         # Qdrant collection setup and writes
```

## Getting started

### Prerequisites

- Python 3.11 and [uv](https://docs.astral.sh/uv/)
- Docker, to run the backing services
- An OpenAI API key and an Anthropic API key

### 1. Start the backing services

```bash
docker run -d --name rag-postgres -p 5432:5432 \
  -e POSTGRES_USER=raguser -e POSTGRES_PASSWORD=ragpassword -e POSTGRES_DB=ragdb postgres:16
docker run -d --name rag-qdrant -p 6333:6333 qdrant/qdrant
docker run -d --name rag-redis  -p 6379:6379 redis:7
docker run -d --name rag-minio  -p 9000:9000 -p 9001:9001 \
  -e MINIO_ROOT_USER=ragminio -e MINIO_ROOT_PASSWORD=ragminiosecret \
  minio/minio server /data --console-address ":9001"
```

### 2. Configure

Create a `.env` file in the project root. The default hostnames (`postgres`, `qdrant`, ...) are Docker service names, so point them at `localhost` when running the app directly:

```env
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=sk-ant-...

POSTGRES_HOST=localhost
QDRANT_HOST=localhost
REDIS_HOST=localhost
MINIO_ENDPOINT=localhost:9000
```

### 3. Install and run

```bash
uv sync

# API (http://localhost:8000, interactive docs at /docs)
uv run uvicorn app.main:app --reload

# Background worker, in a second terminal
uv run arq app.worker.WorkerSettings
```

The first request that uses reranking downloads the `bge-reranker-v2-m3` model (about 2 GB).

## Configuration

Every setting in [app/config.py](app/config.py) can be overridden by an environment variable with the same name in upper case. The most useful ones:

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | (empty) | Required |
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

The chat stream sends these events: `token` (`{"text"}`), `citations` (`{"citations": [...]}`), `no_context` (`{"message"}`) and finally `done` (`{"message_id", "conversation_id"}`). Send the `conversation_id` back in the next request to continue the conversation.

## Known issues

These were found by reading the code and confirmed by importing and running parts of it (December 2026). The first group stops the app from starting at all.

**App won't start**

- [ ] [app/config.py](app/config.py): `postgres_port` and `qdrant_port` are typed `str` but default to numbers, so settings validation fails. Change both to `int`.
- [ ] [app/models/chunk.py](app/models/chunk.py): `primary_key`/`default` are passed to `UUID(...)` instead of `mapped_column(...)`, and `index=True` is passed to `ForeignKey(...)`.
- [ ] [app/models/eval_question.py](app/models/eval_question.py): `nullable=True` is inside `ForeignKey(...)`, and `Mapped["Document" | None]` raises a `TypeError`. Use `Mapped["Document | None"]`.
- [ ] [app/models/ingestion_job.py](app/models/ingestion_job.py): `value_callable` should be `values_callable`.
- [ ] [app/ingestion/chunking/__init__.py](app/ingestion/chunking/__init__.py) is empty, but other modules import `ChunkData`, `get_chunker` and `STRATEGY_NAMES` from it.
- [ ] [app/core/embedders.py](app/core/embedders.py) defines `close_embedder()`, but `main.py` and `worker.py` import `close_embedders`.
- [ ] `asyncpg` (Postgres driver) and `python-multipart` (needed for file uploads) are missing from `pyproject.toml`.
- [ ] Nothing creates the database tables: there are no Alembic migrations and no `create_all`.

**Fails at runtime**

- [ ] [app/ingestion/embeddings/openai_provider.py](app/ingestion/embeddings/openai_provider.py): `len(texts, self.batch_size)` should be `len(texts), self.batch_size`, and `inputs=` should be `input=`. Every upload and every chat fails.
- [ ] [app/generation/anthropic_provider.py](app/generation/anthropic_provider.py): `self._client.message.stream` should be `messages.stream`. Every chat answer fails.
- [ ] Enum typos: `DocumentStatus.PROCESSIONG`, `IngestionJobStatus.COMPELEED` and `MessageRole.ASSISTENT`, while the code uses the correct spellings. Ingestion and chat crash.
- [ ] [app/core/clients.py](app/core/clients.py): `get_collection()` is called without a collection name, so `/health/ready` always reports Qdrant as down.
- [ ] [app/core/auth.py](app/core/auth.py): raising `HTTPException` inside middleware returns a 500 instead of a 401. Return a `JSONResponse` instead, as `rate_limit.py` does.

**Smaller things**

- [ ] No `docker-compose.yml`, although the default hostnames assume one.
- [ ] No tests.
- [ ] The semantic cache uses Redis `KEYS`, which slows down as the cache grows.
- [ ] The table name `ingesion_jobs` is misspelled. Fix it before the first migration.

## License

No license has been chosen yet.
