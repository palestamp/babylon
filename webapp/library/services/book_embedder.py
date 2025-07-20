import logging
import os
from typing import Optional, List

from openai import OpenAI

from ..models import Book, BookEmbedding

logger = logging.getLogger(__name__)


class BookEmbedder:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.client = OpenAI(api_key=self.api_key)
        self.model_version = "text-embedding-3-small"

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

        try:
            # Generate embedding using OpenAI
            response = self.client.embeddings.create(
                model=self.model_version,
                input=text_representation
            )
            
            embedding_vector = response.data[0].embedding
            
            # Create or update BookEmbedding
            book_embedding, created = BookEmbedding.objects.update_or_create(
                book=book,
                defaults={
                    'embedding_vector': embedding_vector,
                    'model_version': self.model_version
                }
            )
            
            logger.info(f"{'Created' if created else 'Updated'} embedding for book {book.id}: {book.title}")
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
            
        # Add description if available
        if book.description:
            # Remove tags from description for cleaner embedding
            description_without_tags = self._remove_tags_from_description(book.description)
            if description_without_tags:
                parts.append(f"Description: {description_without_tags}")
        
        # Add hierarchical tags
        tags = book.tags()
        if tags:
            # Convert tags to more natural text
            tag_text = self._tags_to_natural_text(tags)
            if tag_text:
                parts.append(f"Categories: {tag_text}")
        
        # Add additional metadata
        if book.publisher:
            parts.append(f"Publisher: {book.publisher}")
        if book.first_publish_year:
            parts.append(f"Published: {book.first_publish_year}")
        if book.language_code:
            parts.append(f"Language: {book.language_code}")
            
        return "\n".join(parts)

    def _remove_tags_from_description(self, description: str) -> str:
        """Remove hashtags from description to clean up the text."""
        import re
        from ..models import TAG_RE
        
        # Remove tags but keep the rest of the text
        cleaned = re.sub(TAG_RE, '', description)
        # Clean up extra whitespace
        cleaned = ' '.join(cleaned.split())
        return cleaned.strip()

    def _tags_to_natural_text(self, tags: List[str]) -> str:
        """Convert hashtags to more natural text for embedding."""
        # Remove # prefix and convert dashes to spaces
        natural_tags = []
        for tag in tags:
            tag_text = tag.lstrip('#').replace('-', ' ')
            natural_tags.append(tag_text)
        
        return ', '.join(natural_tags)

    def needs_embedding_update(self, book: Book) -> bool:
        """Check if book needs embedding generation or update."""
        try:
            embedding = book.embedding
            # Check if model version has changed
            return embedding.model_version != self.model_version
        except BookEmbedding.DoesNotExist:
            # No embedding exists
            return True