import logging
import typing as t
from dataclasses import dataclass, field

from django.db import transaction

from ..models import Book, ImageData, Work
from ..populate import BookInfoProvider
from ..populate.models import BookInfo
from . import lists as list_service
from . import suggestions
from .ai import ai_enabled
from .book_embedder import refresh_embedding
from .book_images import refresh_cover
from .description_improver import DescriptionImprover
from .isbn import books_with
from .task_progress import ProgressWriter, UserFacingError
from .works_researcher import find_works

logger = logging.getLogger(__name__)


class BookInfoNotFound(UserFacingError):
    """Nothing to call the book: the lookup failed or found no title, and the form has none."""


class AlreadyThere(UserFacingError):
    """The edition is in the library and another copy wasn't asked for."""


@dataclass
class CreationOptions:
    collect_missing_attributes: bool = False
    improve_description: bool = False
    collect_works: bool = False
    another_copy: bool = False  # the ISBN may be in the library already


@dataclass
class CreationResult:
    book: Book
    warnings: list[str] = field(default_factory=list)


def create_book(
    data: dict[str, t.Any],
    options: CreationOptions,
    progress: ProgressWriter,
    reader: int | None = None,
) -> CreationResult:
    """Create a book from form data. Enrichment (scrape, description, `reader`'s
    lists, works) is best-effort: a failing step adds a warning instead of aborting.
    When an earlier attempt already saved the book, only what may be missing is done.

    Raises BookInfoNotFound when scraping fails and there is no title to save.
    """
    warnings: list[str] = []
    book = progress.saved_book()
    if book is None:
        book, improver = _save_new(dict(data), options, progress, warnings, reader)
        refresh_cover(book)
    else:
        improver = _make_improver(warnings) if options.improve_description else None
        if not ImageData.objects.filter(book=book).exists():
            refresh_cover(book)
    refresh_embedding(book)  # skips unchanged text

    if improver and book.author and book.title and reader is not None:
        _add_suggested_lists(improver, book, reader, warnings)

    if options.collect_works and not book.works.exists():
        progress.write("Looking up works...")
        _add_works(book, warnings)

    return CreationResult(book=book, warnings=warnings)


def _save_new(
    data: dict[str, t.Any], options: CreationOptions, progress: ProgressWriter, warnings: list[str], reader: int | None
) -> tuple[Book, DescriptionImprover | None]:
    titled = bool(data.get("title"))  # with a title typed, the page has already said what it may repeat
    if options.collect_missing_attributes:
        info = _scrape(data, progress)
        if info is not None:
            data.update(info.as_dict() | {k: v for k, v in data.items() if v})
        elif not data.get("title"):
            raise BookInfoNotFound("failed to scrape book info")
        else:
            warnings.append("Could not fetch book info from external providers.")

    if not str(data.get("title") or "").strip():  # a lookup may answer without one
        raise BookInfoNotFound("No title was found for this book. Fill in the title and submit again.")

    if not options.another_copy and books_with(data.get("isbn")):  # a lookup may be what gave the ISBN
        raise AlreadyThere(
            f"ISBN {data['isbn']} is in the library already, so nothing was added. To add another copy, go back to "
            "the form and tick the box for it."
        )

    if not titled and not options.another_copy:  # before saving, so that it can't find itself
        found = suggestions.for_title(reader, str(data.get("author") or ""), str(data["title"]))
        if found:
            named = "; ".join(f"{one.title} ({one.in_volume or one.state})" for one in found)
            warnings.append(f"You may already have this: {named}.")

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

    with transaction.atomic():  # the book and that it was saved, or neither
        book.save()
        progress.saved(book)

    return book, improver


def _scrape(data: dict[str, t.Any], progress: ProgressWriter) -> BookInfo | None:
    logger.info("collecting missing book attributes from external providers")
    try:
        return BookInfoProvider(progress).get_book_info(isbn=data.get("isbn"), goodreads_id=data.get("goodreads_id"))
    except Exception:
        logger.exception("book info lookup failed")
        return None


def _make_improver(warnings: list[str]) -> DescriptionImprover | None:
    if not ai_enabled():
        warnings.append("Description not improved: OPENAI_API_KEY is not configured.")
        return None
    try:
        return DescriptionImprover()
    except Exception:
        logger.exception("could not create the description improver")
        warnings.append("Could not improve the description.")
        return None


def _add_suggested_lists(improver: DescriptionImprover, book: Book, reader: int, warnings: list[str]) -> None:
    try:
        suggested = improver.suggest_lists(reader, book.title or "", book.author or "")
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
        Work.objects.bulk_create(Work(book=book, title=c.title, number_of_pages=c.number_of_pages) for c in candidates)
    except Exception:
        logger.exception("saving works failed for book %s", book.pk)
        warnings.append("Could not save the works.")
