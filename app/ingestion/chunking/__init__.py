from app.ingestion.chunking.base import ChunkData, ChunkingStrategy
from app.ingestion.chunking.fixed import FixedSizeChunker
from app.ingestion.chunking.parent_child import ParentChildChunker
from app.ingestion.chunking.semantic import SemanticChunker
from app.ingestion.embeddings.base import EmbeddingProvider

STRATEGY_NAMES: list[str] = [
    FixedSizeChunker.name,
    ParentChildChunker.name,
    SemanticChunker.name,
]


def get_chunker(strategy: str, embedder: EmbeddingProvider | None = None) -> ChunkingStrategy:
    """Returns a chunker for the given strategy name. `embedder` is only
    used by the semantic strategy, which needs sentence embeddings to find
    topic boundaries."""
    if strategy == FixedSizeChunker.name:
        return FixedSizeChunker()
    if strategy == ParentChildChunker.name:
        return ParentChildChunker()
    if strategy == SemanticChunker.name:
        if embedder is None:
            raise ValueError("The semantic chunking strategy requires an embedder")
        return SemanticChunker(embedder=embedder)
    raise ValueError(f"Unknown chunking strategy '{strategy}'. Must be one of {STRATEGY_NAMES}")


__all__ = [
    "STRATEGY_NAMES",
    "ChunkData",
    "ChunkingStrategy",
    "FixedSizeChunker",
    "ParentChildChunker",
    "SemanticChunker",
    "get_chunker",
]
