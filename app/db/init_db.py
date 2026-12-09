from app.core.logging import get_logger
from app.db.session import engine
from app.models.base import Base

# Every model module must be imported so its table is registered on
# Base.metadata before create_all runs.
from app.models import (  # noqa: F401
    chunk,
    conversation,
    document,
    eval_question,
    evaluation,
    ingestion_job,
    message,
)

logger = get_logger(__name__)


async def create_tables() -> None:
    """Creates any missing tables on startup. It never alters an existing
    table, so once the schema starts changing in production, switch to
    Alembic migrations instead."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("database_tables_ready")
