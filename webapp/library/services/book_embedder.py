import hashlib
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import batched

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import Book, BookEmbedding
from .ai import AIUnavailable, ai_enabled, embed
from .semantic_recommender import SemanticRecommender

logger = logging.getLogger(__name__)

# Book fields that go into the embedded text (and nothing else: lists are each person's own, so they stay out).
EMBEDDED_FIELDS = (
    "title",
    "author",
    "description",
    "publisher",
    "first_publish_year",
    "language_code",
)


def embedded_values(book: Book) -> tuple[object, ...]:
    return tuple(getattr(book, name) for name in EMBEDDED_FIELDS)


def refresh_embedding(book: Book) -> None:
    """Re-embed a saved book after its embedded fields changed.

    Call it outside any transaction (it makes a network call). Failures are
    logged, not raised; an unchanged embedded text is skipped by the embedder.
    """
    if not ai_enabled():
        logger.debug("Skipping embedding for book %s: AI is not configured", book.id)
        return
    if not (book.title and book.author):
        logger.debug(f"Skipping embedding for book {book.id}: insufficient content")
        return
    try:
        BookEmbedder().generate_embedding(book)
    except Exception:
        logger.exception(f"Failed to generate embedding for book {book.id}")


@dataclass
class EmbeddingBatchResult:
    """Outcome of embedding several books; `up_to_date` ones needed no request."""

    embedded: int = 0
    up_to_date: int = 0
    failed: int = 0

    @property
    def succeeded(self) -> int:
        return self.embedded + self.up_to_date


class BookEmbedder:
    def __init__(self) -> None:
        self.model_version: str = settings.AI_EMBEDDING_MODEL

    def generate_embedding(self, book: Book) -> BookEmbedding | None:
        """Generate the embedding for a single book (None if it couldn't be made)."""
        self.generate_embeddings_batch([book])
        return BookEmbedding.objects.filter(book=book).first() or None

    def generate_embeddings_batch(self, books: Sequence[Book]) -> EmbeddingBatchResult:
        """Embed books with one request per `AI_EMBEDDING_BATCH_SIZE` books.

        Books whose embedded text is unchanged are skipped. Call it outside any
        transaction: each chunk is one network call followed by short writes.
        """
        result = EmbeddingBatchResult()
        if not books:
            return result
        if not ai_enabled():
            logger.error("OpenAI API key not found")
            result.failed = len(books)
            return result

        existing = {e.book_id: e for e in BookEmbedding.objects.filter(book__in=books)}
        pending: list[tuple[Book, str, str]] = []  # (book, text, input_hash)
        for book in books:
            text = self._create_text_representation(book)
            if not text:
                logger.warning(f"No text content for book {book.id}: {book.title}")
                result.failed += 1
                continue
            input_hash = hashlib.sha256(text.encode()).hexdigest()
            current = existing.get(book.pk)
            if current and current.input_hash == input_hash and current.model_version == self.model_version:
                result.up_to_date += 1  # embedded text unchanged: nothing to recompute
                continue
            pending.append((book, text, input_hash))

        size = max(1, settings.AI_EMBEDDING_BATCH_SIZE)
        for chunk in batched(pending, size, strict=False):
            try:
                vectors = embed([text for _, text, _ in chunk])
            except AIUnavailable as e:
                logger.error(f"Failed to generate embeddings for {len(chunk)} books: {e}")
                result.failed += len(chunk)
                continue
            self._store(chunk, vectors, existing)
            result.embedded += len(chunk)

        logger.info(
            f"Embeddings: {result.embedded} created/updated, "
            f"{result.up_to_date} up to date, {result.failed} failed of {len(books)} books"
        )
        return result

    def _store(
        self,
        chunk: Sequence[tuple[Book, str, str]],
        vectors: list[list[float]],
        existing: dict[int, BookEmbedding],
    ) -> None:
        new, changed = [], []
        for (book, _, input_hash), vector in zip(chunk, vectors, strict=True):
            embedding = existing.get(book.pk)
            if embedding is None:
                embedding = BookEmbedding(book=book)
                new.append(embedding)
            else:
                changed.append(embedding)
            embedding.set_vector(vector)
            embedding.model_version = self.model_version
            embedding.input_hash = input_hash
        with transaction.atomic():
            # bulk_update sets no `auto_now`, and the index in every process knows a change by the latest time. Taken
            # with the write lock held, so that a later commit never has an earlier time.
            now = timezone.now()
            for embedding in changed:
                embedding.updated_at = now
            BookEmbedding.objects.bulk_create(new)
            BookEmbedding.objects.bulk_update(changed, ["vector", "model_version", "input_hash", "updated_at"])
        # The embeddings changed, so these books' recommendations are stale
        recommender = SemanticRecommender()
        for book, _, _ in chunk:
            try:
                recommender.generate_recommendations(book)
            except Exception:
                logger.exception(f"Failed to generate recommendations for book {book.id}")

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
