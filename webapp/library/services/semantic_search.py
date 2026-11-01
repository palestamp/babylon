import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from django.conf import settings
from django.db.models import Count, Max

from ..models import BookEmbedding, unit_vector_bytes
from .ai import AIUnavailable, ai_enabled, embed

logger = logging.getLogger(__name__)

QUERY_CACHE_SIZE = 64


@dataclass(frozen=True)
class EmbeddingIndex:
    """Every book's embedding as one matrix: row i belongs to book `ids[i]`."""

    ids: npt.NDArray[np.int64]
    matrix: npt.NDArray[np.float32]

    def scores(self, vector: npt.NDArray[np.float32]) -> npt.NDArray[np.float32]:
        """Cosine similarity of every row to a unit-length `vector` (a different dimension matches nothing)."""
        if self.matrix.shape[0] == 0 or self.matrix.shape[1] != vector.shape[0]:
            return np.empty(0, dtype=np.float32)
        return self.matrix @ vector

    def vector_of(self, book_id: int) -> npt.NDArray[np.float32] | None:
        rows = np.flatnonzero(self.ids == book_id)
        return self.matrix[rows[0]] if len(rows) else None


_EMPTY = EmbeddingIndex(np.empty(0, dtype=np.int64), np.empty((0, 0), dtype=np.float32))


class _IndexCache:
    """The loaded index and the key it was loaded for."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.entry: tuple[tuple[object, ...], EmbeddingIndex] | None = None


_index_cache = _IndexCache()


def _cache_key() -> tuple[object, ...]:
    """Changes whenever an embedding is added, removed, or rewritten (one aggregate query)."""
    stats = BookEmbedding.objects.aggregate(n=Count("pk"), latest=Max("updated_at"))
    return (settings.AI_EMBEDDING_MODEL, stats["n"], stats["latest"])


def _load_index() -> EmbeddingIndex:
    rows = [
        (book_id, bytes(blob))
        for book_id, blob in BookEmbedding.objects.filter(model_version=settings.AI_EMBEDDING_MODEL)
        .exclude(vector=b"")
        .values_list("book_id", "vector")
    ]
    # Only rows of the most common dimension are comparable with each other
    sizes = [len(blob) for _, blob in rows]
    if sizes:
        wanted = max(set(sizes), key=sizes.count)
        rows = [(book_id, blob) for book_id, blob in rows if len(blob) == wanted]
    if not rows:
        return _EMPTY
    return EmbeddingIndex(
        np.fromiter((book_id for book_id, _ in rows), dtype=np.int64, count=len(rows)),
        np.frombuffer(b"".join(blob for _, blob in rows), dtype=np.float32).reshape(len(rows), -1),
    )


def embedding_index() -> EmbeddingIndex:
    """The embeddings made with the current model, loaded once per process and reloaded when they change.

    Without the cache each search would read every vector (12 KB per book with text-embedding-3-large).
    """
    key = _cache_key()
    with _index_cache.lock:
        entry = _index_cache.entry
    if entry is not None and entry[0] == key:
        return entry[1]
    index = _load_index()
    with _index_cache.lock:
        _index_cache.entry = (key, index)
    return index


def clear_index_cache() -> None:
    with _index_cache.lock:
        _index_cache.entry = None
    _query_vectors.clear()


class _QueryVectors:
    """Small LRU of query embeddings, so paging or re-sorting a search doesn't call OpenAI again."""

    def __init__(self, size: int) -> None:
        self.size = size
        self._items: OrderedDict[tuple[str, str], npt.NDArray[np.float32]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple[str, str]) -> npt.NDArray[np.float32] | None:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        return None

    def put(self, key: tuple[str, str], vector: npt.NDArray[np.float32]) -> None:
        with self._lock:
            self._items[key] = vector
            self._items.move_to_end(key)
            while len(self._items) > self.size:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


_query_vectors = _QueryVectors(QUERY_CACHE_SIZE)


def query_vector(text: str) -> npt.NDArray[np.float32]:
    """Unit-length embedding of a search text. Raises AIUnavailable without a key or when the call fails."""
    key = (settings.AI_EMBEDDING_MODEL, text)
    cached = _query_vectors.get(key)
    if cached is not None:
        return cached
    (values,) = embed([text])
    vector = np.frombuffer(unit_vector_bytes(values), dtype=np.float32)
    _query_vectors.put(key, vector)
    return vector


def semantic_hits(text: str) -> dict[int, float]:
    """{book id: cosine} of the books closest in meaning to `text`, best first.

    At most AI_SEARCH_LIMIT books, all within AI_SEARCH_MARGIN of the best one.
    Books without an embedding can't match. Raises AIUnavailable.
    """
    if not text.strip():
        return {}
    vector = query_vector(text)
    index = embedding_index()
    scores = index.scores(vector)
    if scores.size == 0:
        return {}
    order = np.argsort(-scores, kind="stable")[: max(0, settings.AI_SEARCH_LIMIT)]
    if order.size == 0:
        return {}
    floor = float(scores[order[0]]) - settings.AI_SEARCH_MARGIN
    return {int(index.ids[i]): float(scores[i]) for i in order if scores[i] >= floor}


def semantic_matches(texts: list[str]) -> dict[str, dict[int, float]]:
    """`semantic_hits` for each text. Without a key, or if the call fails, a text has no hits: it matches nothing."""
    if not texts:
        return {}
    if not ai_enabled():
        logger.info("Semantic search skipped: AI is not configured")
        return {text: {} for text in texts}
    matches: dict[str, dict[int, float]] = {}
    for text in texts:
        try:
            matches[text] = semantic_hits(text)
        except AIUnavailable as e:
            logger.warning(f"Semantic search failed for {text!r}: {e}")
            matches[text] = {}
    return matches
