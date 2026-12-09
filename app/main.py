import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import chat, context, documents, eval, health, retrieve
from app.config import get_settings
from app.core.auth import APIKeyMiddleware
from app.core.clients import close_clients
from app.core.embedders import close_embedders
from app.core.llm import close_llm_provider
from app.core.logging import configure_logging, get_logger
from app.core.rate_limit import RateLimitMiddleware
from app.core.reranker import get_reranker
from app.core.storage import ensure_bucket_exists
from app.core.telemetry import setup_tracing
from app.db.init_db import create_tables
from app.db.session import engine
from app.vectorstore.qdrant_setup import ensure_collection_exists

settings = get_settings()
configure_logging()
logger = get_logger(__name__)


async def _warm_up_reranker() -> None:
    try:
        await get_reranker().warm_up()
        logger.info("reranker_ready", model=settings.rerank_model_name)
    except Exception as exc:
        # Not fatal: the first chat request will retry the load.
        logger.warning("reranker_warm_up_failed", error=str(exc))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    logger.info("starting_up", environment=settings.environment)
    await create_tables()
    await ensure_collection_exists()
    await ensure_bucket_exists()
    # Load the reranker in the background so startup isn't blocked by the
    # model download, but the first chat doesn't have to wait for it either.
    warm_up_task = asyncio.create_task(_warm_up_reranker())
    yield
    warm_up_task.cancel()
    logger.info("shutting_down")
    await close_clients()
    await close_embedders()
    await close_llm_provider()
    await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    lifespan=lifespan,
)

setup_tracing(app)

# Middleware: Starlette runs the LAST-added middleware FIRST (outermost).
# CORS is added last so it handles browser preflight requests and adds its
# headers to every response, including 401/429s from the layers below it.
app.add_middleware(RateLimitMiddleware)
app.add_middleware(APIKeyMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(documents.router)
app.include_router(retrieve.router)
app.include_router(context.router)
app.include_router(chat.router)
app.include_router(eval.router)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all so an unexpected error returns a clean JSON 500 instead of
    leaking a stack trace to the client. The real trace still goes to logs."""
    logger.error("unhandled_exception", path=request.url.path, error=str(exc))
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


@app.get("/")
async def root() -> dict:
    return {"name": settings.app_name, "environment": settings.environment}
