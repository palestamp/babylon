import logging
from typing import List, Optional, Sequence, Tuple

import numpy as np
import numpy.typing as npt
from django.db import transaction

from ..models import Book, BookEmbedding, BookRecommendation, defer_cover_blobs

logger = logging.getLogger(__name__)


def cosine_similarity(vector1: Sequence[float], vector2: Sequence[float]) -> float:
    """Cosine similarity of two vectors, clamped to [-1, 1]; 0.0 if either is all zeros."""
    if len(vector1) != len(vector2):
        raise ValueError("Vectors must have the same length")
    a = np.asarray(vector1, dtype=np.float64)
    b = np.asarray(vector2, dtype=np.float64)
    norm = float(np.linalg.norm(a) * np.linalg.norm(b))
    if norm == 0:
        return 0.0
    return max(-1.0, min(1.0, float(a @ b) / norm))


class SemanticRecommender:
    """Recommendations by embedding similarity.

    Embeddings are stored unit-length, so similarity against the whole library
    is one matrix-vector product. Reading recommendations never writes: they are
    regenerated when a book's embedding changes, or on demand.
    """

    def __init__(self, min_similarity: float = 0.5, max_recommendations: int = 6):
        self.min_similarity = min_similarity
        self.max_recommendations = max_recommendations

    def _similarities(
        self, source_book: Book
    ) -> Optional[Tuple[npt.NDArray[np.int64], npt.NDArray[np.float32]]]:
        """(book ids, scores) of every other embedded book, or None if the book has no embedding."""
        try:
            source = source_book.embedding
        except BookEmbedding.DoesNotExist:
            return None

        source_blob = bytes(source.vector)
        rows = [
            (book_id, bytes(blob))
            for book_id, blob in BookEmbedding.objects.exclude(
                book_id=source_book.id
            ).values_list("book_id", "vector")
        ]
        # A different embedding model gives a different dimension: not comparable
        rows = [(book_id, blob) for book_id, blob in rows if len(blob) == len(source_blob)]
        if not rows or not source_blob:
            return np.empty(0, dtype=np.int64), np.empty(0, dtype=np.float32)

        ids = np.fromiter((book_id for book_id, _ in rows), dtype=np.int64, count=len(rows))
        matrix = np.frombuffer(b"".join(blob for _, blob in rows), dtype=np.float32).reshape(
            len(rows), -1
        )
        return ids, matrix @ np.frombuffer(source_blob, dtype=np.float32)

    def similar_books(
        self, book: Book, limit: int, min_similarity: Optional[float] = None
    ) -> List[Tuple[Book, float]]:
        """The `limit` most similar books with their scores, best first. Read-only."""
        result = self._similarities(book)
        if result is None:
            return []
        ids, scores = result
        if min_similarity is not None:
            keep = scores >= min_similarity
            ids, scores = ids[keep], scores[keep]
        order = np.argsort(-scores, kind="stable")[:limit]
        books = Book.objects.in_bulk([int(ids[i]) for i in order])
        return [
            (books[int(ids[i])], float(np.clip(scores[i], -1.0, 1.0)))
            for i in order
            if int(ids[i]) in books
        ]

    def generate_recommendations(self, source_book: Book) -> List[BookRecommendation]:
        """Recompute and store the recommendations for a book."""
        if not BookEmbedding.objects.filter(book=source_book).exists():
            logger.warning(
                f"No embedding found for book {source_book.id}: {source_book.title}"
            )
            return []

        top = self.similar_books(
            source_book, self.max_recommendations, self.min_similarity
        )
        with transaction.atomic():
            BookRecommendation.objects.filter(source_book=source_book).delete()
            recommendations = BookRecommendation.objects.bulk_create(
                BookRecommendation(
                    source_book=source_book,
                    recommended_book=recommended_book,
                    similarity_score=score,
                    recommendation_type=BookRecommendation.Type.SEMANTIC,
                )
                for recommended_book, score in top
            )

        logger.info(
            f"Generated {len(recommendations)} recommendations for {source_book.title}"
        )
        return recommendations

    def generate_recommendations_batch(self, books: List[Book]) -> int:
        """Generate recommendations for multiple books. Returns count of successful generations."""
        success_count = 0

        for book in books:
            try:
                if self.generate_recommendations(book):
                    success_count += 1
            except Exception as e:
                logger.error(f"Failed to generate recommendations for {book.id}: {e}")

        logger.info(f"Generated recommendations for {success_count}/{len(books)} books")
        return success_count

    def calculate_cosine_similarity(
        self, vector1: Sequence[float], vector2: Sequence[float]
    ) -> float:
        return cosine_similarity(vector1, vector2)

    def get_recommendations(self, source_book: Book) -> List[BookRecommendation]:
        """Stored recommendations for a book. Never writes or computes similarity."""
        return list(
            BookRecommendation.objects.filter(source_book=source_book)
            .select_related("recommended_book", "recommended_book__book_image")
            .defer(*defer_cover_blobs("recommended_book__book_image"))
            .order_by("-similarity_score")
        )

    def find_similar_books(
        self, book: Book, limit: int = 10
    ) -> List[Tuple[Book, float]]:
        """Find similar books without storing recommendations."""
        return self.similar_books(book, limit)

    def needs_recommendation_update(self, book: Book) -> bool:
        """True if the book has an embedding but no recommendations newer than it.

        Depends only on this book's own embedding, not on edits to other books.
        """
        try:
            embedding = book.embedding
        except BookEmbedding.DoesNotExist:
            return False  # Can't generate recommendations without embedding

        oldest = (
            BookRecommendation.objects.filter(source_book=book)
            .order_by("created_at")
            .values_list("created_at", flat=True)
            .first()
        )
        return oldest is None or oldest < embedding.updated_at
