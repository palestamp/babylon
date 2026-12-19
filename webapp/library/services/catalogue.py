"""The library as flat rows for the MCP tools: one row per book (volume) and per work inside it.

Everything is loaded in a constant number of queries (the whole library is a few thousand
rows), then filtered and matched in memory.
"""

import datetime as dt
import re
import typing as t
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property

from django.db.models import Avg, Count, Max
from django.utils import timezone

from webapp.mcp_server.registry import ToolError

from ..models import Book, ListAssignment, Review, Work
from . import matching
from .book_status import OWNERSHIP_STATES, ownership_state_expr


class CatalogueError(ToolError, ValueError):  # a ValueError for the callers that catch one
    """A request the library can't answer; the message says what to ask instead."""


@dataclass(frozen=True)
class Row:
    id: str  # "b12" for a book (a volume), "w34" for a work inside one
    author: str
    title: str
    lang: str
    state: str  # one of OWNERSHIP_STATES (a work has its book's)
    finished: dt.date | None  # when it was last read, if it was
    read: bool
    rating: int | None
    shelves: tuple[str, ...]
    in_vol: str  # id of the book a work is in, "" for a book
    book_id: int
    pages: int | None = None


@dataclass(frozen=True)
class ReadEvent:
    date: dt.date
    id: str  # "b12" or "w34"
    author: str
    title: str
    lang: str
    pages: int | None
    rating: int | None
    review: str


_SINCE = re.compile(r"^\s*(\d+)\s*(day|week|month|year)s?\s*$", re.IGNORECASE)
_SINCE_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}


def parse_since(text: str | None, today: dt.date | None = None) -> dt.date | None:
    """A date ("2026-04-01") or an age ("6 months", "2 weeks"; days, weeks, months, years) as a date."""
    if not text or not text.strip():
        return None
    today = today or timezone.localdate()
    if match := _SINCE.match(text):
        return today - dt.timedelta(days=int(match.group(1)) * _SINCE_DAYS[match.group(2).lower()])
    try:
        return dt.date.fromisoformat(text.strip())
    except ValueError:
        raise CatalogueError(
            f'Can\'t read since="{text}"; use a date like 2026-04-01 or an age like "6 months".'
        ) from None


def short_authors(authors: set[str]) -> dict[str, str]:
    """Surname for each author, with the initial when two authors share one."""
    by_surname: dict[str, set[str]] = defaultdict(set)
    for author in authors:
        by_surname[matching.fold(author.split()[-1]) if author.split() else ""].add(author)
    short = {}
    for surnames in by_surname.values():
        for author in surnames:
            words = author.split()
            surname = words[-1] if words else author
            short[author] = f"{surname}, {words[0][0]}." if len(surnames) > 1 and len(words) > 1 else surname
    return short


class Library:
    """A snapshot of every book and work, with one reader's review summaries, work reads and shelves (`reader`: a
    user's pk, see `library.access.reader`; None reads nothing and has no shelves)."""

    def __init__(self, reader: int | None) -> None:
        self.reader = reader
        # values() never loads the cover blobs
        books = Book.objects.annotate(state=ownership_state_expr(reader)).values(
            "id", "author", "title", "language_code", "number_of_pages", "state"
        )
        reviews = {
            r["book_id"]: r
            for r in Review.objects.of(reader)
            .order_by()
            .values("book_id")
            .annotate(n=Count("pk"), avg=Avg("rating"), last=Max("date_read"))
        }
        shelves: dict[int, list[str]] = defaultdict(list)
        assignments = ListAssignment.objects.filter(list__user_id=reader or 0)  # no one has pk 0
        for book_id, name in assignments.order_by("list__name").values_list("book_id", "list__name"):
            shelves[book_id].append(name)
        self.shelf_names = sorted({name for names in shelves.values() for name in names})
        self.books: list[Row] = []
        for b in books.order_by("id"):
            review = reviews.get(b["id"])
            self.books.append(
                Row(
                    id=f"b{b['id']}",
                    author=b["author"] or "",
                    title=b["title"] or "",
                    lang=b["language_code"] or "",
                    state=b["state"],
                    finished=review["last"] if review else None,
                    read=review is not None,
                    rating=round(review["avg"]) if review and review["avg"] else None,
                    shelves=tuple(shelves.get(b["id"], ())),
                    in_vol="",
                    book_id=b["id"],
                    pages=b["number_of_pages"],
                )
            )
        by_id = {row.book_id: row for row in self.books}
        self.works: list[Row] = []
        works: t.Any = Work.objects.with_reads(reader)  # `read` and `date_read` are annotations
        for w in works.order_by("book_id", "position", "id").values(
            "id", "book_id", "title", "read", "date_read", "number_of_pages"
        ):
            parent = by_id[w["book_id"]]
            self.works.append(
                Row(
                    id=f"w{w['id']}",
                    author=parent.author,
                    title=w["title"],
                    lang=parent.lang,
                    state=parent.state,
                    finished=w["date_read"],
                    read=w["read"],
                    rating=None,
                    shelves=parent.shelves,
                    in_vol=parent.id,
                    book_id=parent.book_id,
                    pages=w["number_of_pages"],
                )
            )
        self.by_id = {row.id: row for row in (*self.books, *self.works)}
        works_of: dict[int, list[Row]] = defaultdict(list)
        for work in self.works:
            works_of[work.book_id].append(work)
        self._works_of = works_of

    @cached_property
    def index(self) -> matching.LibraryIndex:
        return matching.LibraryIndex(
            matching.Entry(r.id, r.book_id, r.author, r.title, is_work=bool(r.in_vol)) for r in self.by_id.values()
        )

    @cached_property
    def short_author(self) -> dict[str, str]:
        return short_authors({b.author for b in self.books if b.author})

    def rows(self, include_nested: bool = True) -> list[Row]:
        """Books in id order, each followed by its works."""
        rows: list[Row] = []
        for book in self.books:
            rows.append(book)
            if include_nested:
                rows.extend(self._works_of.get(book.book_id, ()))
        return rows

    def shelf(self, name: str) -> str:
        """The shelf called `name` (any case)."""
        wanted = matching.fold(name)
        for shelf in self.shelf_names:
            if matching.fold(shelf) == wanted:
                return shelf
        raise CatalogueError(f'No shelf called "{name}"; shelves: {", ".join(self.shelf_names) or "none"}.')

    def where(self, row: Row) -> str:
        """What a hit is inside of: "" for a book, "in b88: Author, Title" for a work."""
        if not row.in_vol:
            return ""
        volume = self.by_id[row.in_vol]
        return f"in {volume.id}: {self.short_author.get(volume.author, volume.author)}, {volume.title}"


def author_matches(author: str, query: str) -> bool:
    """Every word of `query` is (nearly) a word of `author`, in any script."""
    words = matching.skeleton_tokens(author)
    return all(any(matching.token_similarity(q, w) > 0 for w in words) for q in matching.skeleton_tokens(query))


def snapshot(
    library: Library,
    states: list[str] | None = None,
    status: str | None = None,
    shelves: list[str] | None = None,
    language: str | None = None,
    author: str | None = None,
    include_nested: bool = True,
) -> list[Row]:
    """The rows matching every given filter; an empty or missing filter lets everything through."""
    for state in states or ():
        if state not in OWNERSHIP_STATES:
            raise CatalogueError(f'Unknown state "{state}"; use any of: {", ".join(OWNERSHIP_STATES)}.')
    if status not in (None, "", "finished", "unread"):
        raise CatalogueError(f'Unknown status "{status}"; use "finished" or "unread".')
    wanted_shelves = {library.shelf(name) for name in shelves or ()}
    rows = []
    for row in library.rows(include_nested):
        if states and row.state not in states:
            continue
        if status and row.read != (status == "finished"):
            continue
        if wanted_shelves and not wanted_shelves.intersection(row.shelves):
            continue
        if language and row.lang != language.lower():
            continue
        if author and not author_matches(row.author, author):
            continue
        rows.append(row)
    return rows


def reading_events(library: Library, since: dt.date | None = None, include_reviews: bool = True) -> list[ReadEvent]:
    """The library's reader's finished reads, newest first: every review, plus works marked read on a day their book
    has no review."""
    reviews = (
        Review.objects.of(library.reader)
        .order_by("-date_read", "-id")
        .values("id", "book_id", "date_read", "rating", "review")
    )
    if since:
        reviews = reviews.filter(date_read__gte=since)
    events = []
    review_days = set()
    for r in reviews:
        book = library.by_id[f"b{r['book_id']}"]
        review_days.add((r["book_id"], r["date_read"]))
        events.append(
            ReadEvent(
                date=r["date_read"],
                id=book.id,
                author=book.author,
                title=book.title,
                lang=book.lang,
                pages=book.pages,
                rating=r["rating"],
                review=(r["review"] or "") if include_reviews else "",
            )
        )
    for work in library.works:
        if not (work.read and work.finished) or (since and work.finished < since):
            continue
        if (work.book_id, work.finished) not in review_days:
            events.append(ReadEvent(work.finished, work.id, work.author, work.title, work.lang, work.pages, None, ""))
    events.sort(key=lambda e: e.date, reverse=True)
    return events
