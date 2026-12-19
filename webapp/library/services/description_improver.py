import logging
import re

from django.utils.text import slugify

from ..models import Book, List
from .ai import complete
from .ai.prompts import SYSTEM_CATEGORIES, SYSTEM_DESCRIPTION, book_reference

logger = logging.getLogger(__name__)


class DescriptionImprover:
    """Writes descriptions and suggests lists. Raises AIUnavailable when the AI
    is not configured or a request fails."""

    def improve_description(self, book: Book) -> Book:
        if book.author and book.title:
            description = self.generate_description(book.title, book.author)
            if description:
                book.description = description
        return book

    def generate_description(self, book_title: str = "", book_author: str = "") -> str | None:
        return (
            complete(
                SYSTEM_DESCRIPTION,
                book_reference(book_title, book_author),
                max_tokens=800,
                temperature=0.7,
            )
            or None
        )

    def suggest_lists(self, reader: int | None, book_title: str = "", book_author: str = "") -> list[List]:
        """Ask the model for categories and return only the matching existing
        lists of `reader` (see `library.access.reader`). Never creates lists."""
        content = complete(
            SYSTEM_CATEGORIES,
            book_reference(book_title, book_author),
            max_tokens=800,
            temperature=0.7,
        )
        slugs = {slugify(c) for c in re.findall(r"#([a-zA-Z0-9][a-zA-Z0-9-]*)", content)}
        return list(List.objects.of(reader).filter(slug__in=slugs))
