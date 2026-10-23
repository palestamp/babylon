import hashlib
import logging
import os
from typing import Optional, List

from openai import OpenAI

from ..models import Book, BookEmbedding
from .semantic_recommender import SemanticRecommender

logger = logging.getLogger(__name__)

# Book fields that go into the embedded text (lists are the other input).
EMBEDDED_FIELDS = (
    "title", "author", "description", "publisher", "first_publish_year", "language_code",
)


def embedded_values(book: Book) -> tuple[object, ...]:
    return tuple(getattr(book, name) for name in EMBEDDED_FIELDS)


def refresh_embedding(book: Book) -> None:
    """Re-embed a saved book after its embedded fields changed.

    Call it outside any transaction (it makes a network call). Failures are
    logged, not raised; an unchanged embedded text is skipped by the embedder.
    """
    if not (book.title and book.author):
        logger.debug(f"Skipping embedding for book {book.id}: insufficient content")
        return
    try:
        BookEmbedder().generate_embedding(book)
    except Exception:
        logger.exception(f"Failed to generate embedding for book {book.id}")


class BookEmbedder:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.client = OpenAI(api_key=self.api_key, timeout=30.0)
        self.model_version = "text-embedding-3-large"

    def generate_embedding(self, book: Book) -> Optional[BookEmbedding]:
        """Generate embedding for a single book."""
        if not self.api_key:
            logger.error("OpenAI API key not found")
            return None

        # Create rich text representation
        text_representation = self._create_text_representation(book)

        if not text_representation:
            logger.warning(f"No text content for book {book.id}: {book.title}")
            return None

        input_hash = hashlib.sha256(text_representation.encode()).hexdigest()
        existing = BookEmbedding.objects.filter(book=book).first()
        if (
            existing
            and existing.input_hash == input_hash
            and existing.model_version == self.model_version
        ):
            return existing  # embedded text unchanged: nothing to recompute

        try:
            # Generate embedding using OpenAI
            response = self.client.embeddings.create(
                model=self.model_version, input=text_representation
            )

            book_embedding = existing or BookEmbedding(book=book)
            book_embedding.set_vector(response.data[0].embedding)
            book_embedding.model_version = self.model_version
            book_embedding.input_hash = input_hash
            book_embedding.save()

            logger.info(
                f"{'Updated' if existing else 'Created'} embedding for book {book.id}: {book.title}"
            )
            # The embedding changed, so this book's recommendations are stale
            SemanticRecommender().generate_recommendations(book)
            return book_embedding

        except Exception as e:
            logger.error(f"Failed to generate embedding for book {book.id}: {e}")
            return None

    def generate_embeddings_batch(self, books: List[Book]) -> int:
        """Generate embeddings for multiple books. Returns count of successful embeddings."""
        success_count = 0

        for book in books:
            if self.generate_embedding(book):
                success_count += 1

        logger.info(f"Generated embeddings for {success_count}/{len(books)} books")
        return success_count

    def _create_text_representation(self, book: Book) -> str:
        """Create rich text representation combining book metadata."""
        parts = []

        # Title and author are most important
        if book.title:
            parts.append(f"Title: {book.title}")
        if book.author:
            parts.append(f"Author: {book.author}")

        if book.description:
            description = " ".join(book.description.split())
            if description:
                parts.append(f"Description: {description}")

        list_names = [a.list.name for a in book.list_assignments.select_related("list")]
        if list_names:
            parts.append(f"Categories: {', '.join(list_names)}")

        # Add additional metadata
        if book.publisher:
            parts.append(f"Publisher: {book.publisher}")
        if book.first_publish_year:
            parts.append(f"Published: {book.first_publish_year}")
        if book.language_code:
            parts.append(f"Language: {book.language_code}")

        return "\n".join(parts)

    def needs_embedding_update(self, book: Book) -> bool:
        """Check if book needs embedding generation or update."""
        try:
            embedding = book.embedding
            # Check if model version has changed
            return embedding.model_version != self.model_version
        except BookEmbedding.DoesNotExist:
            # No embedding exists
            return True
