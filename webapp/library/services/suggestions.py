"""What the library may already hold of something: by words searched for, or by an author and title about to be
added. Local matching across scripts and spellings (`matching`), on demand; a suggestion only informs, nothing is
merged or refused because of one."""

from dataclasses import dataclass

from ..models import Book
from . import matching
from .book_search import BookSearch
from .catalogue import Library

SUGGESTIONS = 3
ENOUGH = matching.CANDIDATE_MIN  # higher than search's: a suggestion nobody asked for has to be likely


@dataclass(frozen=True)
class Suggestion:
    book: Book
    title: str  # the book's, or the matched work's
    in_volume: str  # the title of the book a matched work is in; "" for a book
    state: str  # one of `book_status.OWNERSHIP_STATES`
    read: bool
    rating: int | None


def for_search(reader: int | None, search: str) -> list[Suggestion]:
    words = BookSearch().words(search)
    if not words:
        return []
    library = Library(reader)
    return _shown(library, library.index.search(words, SUGGESTIONS, minimum=ENOUGH))


def for_title(reader: int | None, author: str, title: str) -> list[Suggestion]:
    """Books and works whose title is likely this one. The author only rules out: a book by someone else altogether is
    another book, though a work may be in a volume that names its editor or nobody."""
    if not matching.skeleton_tokens(title):
        return []
    library = Library(reader)
    everything = len(library.index.entries)
    # by title alone first: with the author's share, any other title of theirs with a word in common would do
    titled = {
        entry.id
        for hit in library.index.lookup("", title, everything, minimum=ENOUGH)
        for entry in (hit.entry, *hit.also)
    }
    someone = bool(matching.skeleton_tokens(author))
    hits = [
        hit
        for hit in library.index.lookup(author, title, everything, minimum=ENOUGH)
        if hit.entry.id in titled
        and not (someone and hit.field == "title" and hit.entry.author_tokens and not hit.entry.is_work)
    ]
    return _shown(library, hits[:SUGGESTIONS])


def _shown(library: Library, hits: list[matching.Hit]) -> list[Suggestion]:
    """The hits' rows, every edition on its own; a work that only repeats its book's title is the book."""
    entries = [entry for hit in hits for entry in (hit.entry, *hit.also)]
    books_hit = {(entry.book_id, entry.title_tokens) for entry in entries if not entry.is_work}
    entries = [e for e in entries if not (e.is_work and (e.book_id, e.title_tokens) in books_hit)][:SUGGESTIONS]
    if not entries:
        return []
    books = Book.objects.only("title", "author", "publisher", "publish_year", "language_code").in_bulk(
        entry.book_id for entry in entries
    )
    found = []
    for entry in entries:
        row, book = library.by_id[entry.id], books[entry.book_id]
        volume = library.by_id[row.in_vol].title or "Untitled" if row.in_vol else ""
        found.append(Suggestion(book, row.title or "Untitled", volume, row.state, row.read, row.rating))
    return found
