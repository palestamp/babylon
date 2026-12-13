from collections.abc import Iterable
from datetime import date

from django.db import transaction
from django.db.models import Max

from library.models import Book, Work, WorkRead


def add_work(book: Book, *, title: str, number_of_pages: int | None, read: bool, reader: int | None) -> Work:
    """Append a work to the end of the book's table of contents, read today by `reader` if `read` (and they keep
    reading: see `library.access.reader`)."""
    last_position = book.works.aggregate(last=Max("position"))["last"]
    with transaction.atomic():
        work = Work.objects.create(
            book=book,
            title=title,
            number_of_pages=number_of_pages,
            position=0 if last_position is None else last_position + 1,
        )
        if read and reader is not None:
            WorkRead.objects.create(user_id=reader, work=work, date_read=date.today())
    return work


def works_progress(book: Book, works: Iterable[Work]) -> tuple[int, int | None]:
    """Pages read across the works (annotated `with_reads`), and that as a percent of the book's pages (None if
    unknown)."""
    works = list(works)
    read_pages = sum(w.number_of_pages or 0 for w in works if getattr(w, "read"))  # noqa: B009 - an annotation
    percent = None
    if book.number_of_pages and any(w.number_of_pages for w in works):
        percent = round(read_pages / book.number_of_pages * 100)
    return read_pages, percent


def toggle_read(work: Work, reader: int) -> None:
    """Mark `work` read today by `reader`, or unread if they had read it."""
    deleted, _ = WorkRead.objects.filter(user_id=reader, work=work).delete()
    if not deleted:
        WorkRead.objects.create(user_id=reader, work=work, date_read=date.today())


def set_number_of_pages(work: Work, number_of_pages: int | None) -> None:
    work.number_of_pages = number_of_pages
    work.save()


def set_date_read(work: Work, reader: int, date_read: date | None) -> None:
    """Setting a date marks the work read by `reader`; clearing it marks it unread."""
    if date_read is None:
        WorkRead.objects.filter(user_id=reader, work=work).delete()
    else:
        WorkRead.objects.update_or_create(user_id=reader, work=work, defaults={"date_read": date_read})


def import_titles(book: Book, rows: Iterable[tuple[str, int | None]]) -> None:
    """Merge `(title, pages)` rows into the book's works, in the rows' order.

    Titles match existing works case-insensitively; a known page count only
    overwrites with a different one. Works not in `rows` keep their order after
    the imported ones. All writes are batched in one transaction.
    """
    with transaction.atomic():
        saved = list(book.works.all())
        existing = {work.title.lower(): work for work in saved}
        in_order: dict[int, Work] = {}  # keyed by id(), insertion-ordered
        created: list[Work] = []
        updated: dict[int, Work] = {}
        for raw_title, number_of_pages in rows:
            title = raw_title.strip()
            if not title:
                continue
            work = existing.get(title.lower())
            if work:
                if number_of_pages is not None and work.number_of_pages != number_of_pages:
                    work.number_of_pages = number_of_pages
                    updated[id(work)] = work
            else:
                work = Work(book=book, title=title, number_of_pages=number_of_pages)
                existing[title.lower()] = work
                created.append(work)
            in_order.setdefault(id(work), work)

        rest = [w for w in saved if id(w) not in in_order]
        for position, work in enumerate([*in_order.values(), *rest]):
            if work.position != position:
                work.position = position
                if work.pk:
                    updated[id(work)] = work
        Work.objects.bulk_create(created)
        Work.objects.bulk_update(updated.values(), ["number_of_pages", "position"])
