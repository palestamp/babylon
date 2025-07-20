import logging
import math
from typing import List, Tuple, Optional, Dict
from collections import defaultdict

from django.db import transaction
from django.core.cache import cache

from ..models import Book, BookEmbedding, BookRecommendation

logger = logging.getLogger(__name__)


class SemanticRecommender:
    def __init__(self, min_similarity: float = 0.5, max_recommendations: int = 5):
        self.min_similarity = min_similarity
        self.max_recommendations = max_recommendations

    def generate_recommendations(
        self, source_book: Book, force_refresh: bool = False
    ) -> List[BookRecommendation]:
        """Generate recommendations for a single book."""
        cache_key = f"recommendations_{source_book.id}"

        if not force_refresh:
            cached_recommendations = cache.get(cache_key)
            if cached_recommendations is not None:
                return cached_recommendations

        try:
            source_embedding = source_book.embedding
        except BookEmbedding.DoesNotExist:
            logger.warning(
                f"No embedding found for book {source_book.id}: {source_book.title}"
            )
            return []

        # Get all other books with embeddings
        other_books = (
            Book.objects.filter(embedding__isnull=False)
            .exclude(id=source_book.id)
            .select_related("embedding")
        )

        if not other_books.exists():
            logger.info("No other books with embeddings found")
            return []

        # Calculate similarities
        similarities = []
        for book in other_books:
            similarity = self.calculate_cosine_similarity(
                source_embedding.embedding_vector, book.embedding.embedding_vector
            )

            if similarity >= self.min_similarity:
                similarities.append((book, similarity))

        # Sort by similarity and take top recommendations
        similarities.sort(key=lambda x: x[1], reverse=True)
        top_similarities = similarities[: self.max_recommendations]

        # Create or update recommendation records
        recommendations = []

        with transaction.atomic():
            # Clear existing recommendations for this book
            BookRecommendation.objects.filter(source_book=source_book).delete()

            # Create new recommendations
            for recommended_book, similarity_score in top_similarities:
                recommendation = BookRecommendation.objects.create(
                    source_book=source_book,
                    recommended_book=recommended_book,
                    similarity_score=similarity_score,
                    recommendation_type="semantic",
                )
                recommendations.append(recommendation)

        # Cache the results for 1 hour
        cache.set(cache_key, recommendations, 3600)

        logger.info(
            f"Generated {len(recommendations)} recommendations for {source_book.title}"
        )
        return recommendations

    def generate_recommendations_batch(self, books: List[Book]) -> int:
        """Generate recommendations for multiple books. Returns count of successful generations."""
        success_count = 0

        for book in books:
            try:
                recommendations = self.generate_recommendations(
                    book, force_refresh=True
                )
                if recommendations:
                    success_count += 1
                    logger.info(
                        f"Generated {len(recommendations)} recommendations for {book.title}"
                    )
            except Exception as e:
                logger.error(f"Failed to generate recommendations for {book.id}: {e}")

        logger.info(f"Generated recommendations for {success_count}/{len(books)} books")
        return success_count

    def calculate_cosine_similarity(
        self, vector1: List[float], vector2: List[float]
    ) -> float:
        """Calculate cosine similarity between two embedding vectors."""
        if len(vector1) != len(vector2):
            raise ValueError("Vectors must have the same length")

        # Calculate dot product
        dot_product = sum(a * b for a, b in zip(vector1, vector2))

        # Calculate magnitudes
        magnitude1 = math.sqrt(sum(a * a for a in vector1))
        magnitude2 = math.sqrt(sum(a * a for a in vector2))

        # Handle zero magnitude vectors
        if magnitude1 == 0 or magnitude2 == 0:
            return 0.0

        # Calculate cosine similarity
        cosine_similarity = dot_product / (magnitude1 * magnitude2)

        # Clamp to [-1, 1] to handle floating point precision issues
        return max(-1.0, min(1.0, cosine_similarity))

    def get_recommendations(self, source_book: Book) -> List[BookRecommendation]:
        """Get existing recommendations for a book."""
        return list(
            BookRecommendation.objects.filter(source_book=source_book)
            .select_related("recommended_book")
            .order_by("-similarity_score")
        )

    def get_recommendation_stats(self) -> Dict[str, int]:
        """Get statistics about recommendations in the system."""
        stats = {
            "total_books_with_embeddings": BookEmbedding.objects.count(),
            "total_books_with_recommendations": BookRecommendation.objects.values(
                "source_book"
            )
            .distinct()
            .count(),
            "total_recommendations": BookRecommendation.objects.count(),
            "avg_recommendations_per_book": 0,
        }

        if stats["total_books_with_recommendations"] > 0:
            stats["avg_recommendations_per_book"] = round(
                stats["total_recommendations"]
                / stats["total_books_with_recommendations"],
                2,
            )

        return stats

    def find_similar_books(
        self, book: Book, limit: int = 10
    ) -> List[Tuple[Book, float]]:
        """Find similar books without storing recommendations. Useful for one-off queries."""
        try:
            source_embedding = book.embedding
        except BookEmbedding.DoesNotExist:
            return []

        other_books = (
            Book.objects.filter(embedding__isnull=False)
            .exclude(id=book.id)
            .select_related("embedding")
        )

        similarities = []
        for other_book in other_books:
            similarity = self.calculate_cosine_similarity(
                source_embedding.embedding_vector, other_book.embedding.embedding_vector
            )
            similarities.append((other_book, similarity))

        # Sort by similarity and return top results
        similarities.sort(key=lambda x: x[1], reverse=True)
        return similarities[:limit]

    def clear_cache(self, book_id: Optional[int] = None):
        """Clear recommendation cache."""
        if book_id:
            cache_key = f"recommendations_{book_id}"
            cache.delete(cache_key)
        else:
            # Clear all recommendation caches (this is a simple approach)
            # In production, you might want a more sophisticated cache invalidation strategy
            cache.clear()

        logger.info(
            f"Cleared recommendation cache for book {book_id if book_id else 'all books'}"
        )

    def needs_recommendation_update(self, book: Book) -> bool:
        """Check if book needs recommendation generation or update."""
        # Check if book has an embedding
        try:
            embedding = book.embedding
        except BookEmbedding.DoesNotExist:
            return False  # Can't generate recommendations without embedding

        # Check if recommendations exist
        existing_recommendations = BookRecommendation.objects.filter(source_book=book)
        if not existing_recommendations.exists():
            return True

        # Check if recommendations are recent (you might want to refresh periodically)
        # For now, we'll assume recommendations are valid unless manually refreshed
        return False
