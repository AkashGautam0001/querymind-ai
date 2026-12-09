import asyncio
import threading

from app.reranking.base import Reranker


class CrossEncoderReranker(Reranker):
    """Scores (query, passage) pairs with bidirectional attention — slower
    than the embedding-based first-stage retrieval, but far more accurate,
    since it actually reads the query and passage together instead of
    comparing two separately-computed vectors. This is why it's a second
    stage over a small candidate pool, not the only retrieval mechanism.

    Note on scores: cross-encoder outputs are relevance scores for sorting,
    not calibrated probabilities, unless the specific model documents
    otherwise. Don't threshold on an absolute value without checking your
    model's calibration story."""

    def __init__(self, model_name: str = "BAAI/bge-reranker-v2-m3"):
        self.model_name = model_name
        self._model = None
        # Loading runs in worker threads; without a lock, concurrent first
        # requests would each download and load their own copy of the model.
        self._load_lock = threading.Lock()

    def _load_model(self):
        if self._model is None:
            with self._load_lock:
                if self._model is None:
                    # Imported here, not at module level — this dependency
                    # (and the model weights themselves) shouldn't be
                    # required just to import this module.
                    from sentence_transformers import CrossEncoder

                    self._model = CrossEncoder(self.model_name)
        return self._model

    async def warm_up(self) -> None:
        """Downloads and loads the model ahead of the first query."""
        await asyncio.to_thread(self._load_model)

    async def rerank(self, query: str, candidates: list[str]) -> list[float]:
        if not candidates:
            return []

        def _predict() -> list[float]:
            model = self._load_model()
            pairs = [(query, candidate) for candidate in candidates]
            return model.predict(pairs).tolist()

        # CrossEncoder.predict is a synchronous, CPU/GPU-bound torch forward
        # pass — running it directly would block the event loop for the
        # duration of inference.
        return await asyncio.to_thread(_predict)
