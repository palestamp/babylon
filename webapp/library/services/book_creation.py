import logging
import os
import typing as t
from dataclasses import dataclass, field

from django.db import transaction

from ..models import Book, Work
from ..populate import BookInfoProvider
from ..populate.models import BookInfo
from . import lists as list_service
from .book_embedder import refresh_embedding
from .book_images import refresh_cover
from .description_improver import DescriptionImprover
from .notifications import NotificationWriter
from .works_researcher import find_works

logger = logging.getLogger(__name__)


class BookInfoNotFound(Exception):
    """Scraping was requested, failed, and the form has no title to fall back on."""


@dataclass
class CreationOptions:
    collect_missing_attributes: bool = False
    improve_description: bool = False
    collect_works: bool = False


@dataclass
class CreationResult:
    book: Book
    warnings: list[str] = field(default_factory=list)


def description_improver_available() -> bool:
    return bool(os.getenv("OPENAI_API_KEY"))


def create_book(
    data: dict[str, t.Any],
    options: CreationOptions,
    progress: NotificationWriter,
) -> CreationResult:
    """Create a book from form data. Enrichment (scrape, description, lists,
    works) is best-effort: a failing step adds a warning instead of aborting.

    Raises BookInfoNotFound when scraping fails and there is no title to save.
    """
    data = dict(data)
    warnings: list[str] = []

    if options.collect_missing_attributes:
        info = _scrape(data, progress)
        if info is not None:
            data.update(info.as_dict() | {k: v for k, v in data.items() if v})
        elif not data.get("title"):
            raise BookInfoNotFound("failed to scrape book info")
        else:
            warnings.append("Could not fetch book info from external providers.")

    book = Book.from_kwargs(**data)

    improver = None
    if options.improve_description:
        progress.write("Improving description...")
        improver = _make_improver(warnings)
        if improver:
            try:
                book = improver.improve_description(book)
            except Exception:
                logger.exception("description improvement failed")
                warnings.append("Could not improve the description.")
                improver = None

    with transaction.atomic():
        book.save()

    refresh_cover(book)
    refresh_embedding(book)

    if improver and book.author and book.title:
        _add_suggested_lists(improver, book, warnings)

    if options.collect_works:
        progress.write("Looking up works...")
        _add_works(book, warnings)

    return CreationResult(book=book, warnings=warnings)


def _scrape(data: dict[str, t.Any], progress: NotificationWriter) -> t.Optional[BookInfo]:
    logger.info("collecting missing book attributes from external providers")
    try:
        return BookInfoProvider(progress).get_book_info(
            isbn=data.get("isbn"), goodreads_id=data.get("goodreads_id")
        )
    except Exception:
        logger.exception("book info lookup failed")
        return None


def _make_improver(warnings: list[str]) -> t.Optional[DescriptionImprover]:
    if not description_improver_available():
        warnings.append("Description not improved: OPENAI_API_KEY is not configured.")
        return None
    try:
        return DescriptionImprover()
    except Exception:
        logger.exception("could not create the description improver")
        warnings.append("Could not improve the description.")
        return None


def _add_suggested_lists(improver: DescriptionImprover, book: Book, warnings: list[str]) -> None:
    try:
        suggested = improver.suggest_lists(book.title or "", book.author or "")
        with transaction.atomic():
            for list_ in suggested:
                list_service.add_books(list_, [book.pk])
    except Exception:
        logger.exception("list suggestion failed for book %s", book.pk)
        warnings.append("Could not suggest lists.")


def _add_works(book: Book, warnings: list[str]) -> None:
    candidates, error = find_works(book)
    if error:
        warnings.append(error)
    try:
        Work.objects.bulk_create(
            Work(book=book, title=c.title, number_of_pages=c.number_of_pages)
            for c in candidates
        )
    except Exception:
        logger.exception("saving works failed for book %s", book.pk)
        warnings.append("Could not save the works.")
