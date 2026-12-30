"""What the library may already hold of something: by words searched for, or by an author and title about to be
added. Local matching across scripts and spellings (`matching`), on demand; a suggestion only informs, nothing is
merged or refused because of one."""

import re
from dataclasses import dataclass

from ..models import Book
from . import matching
from .catalogue import Library

SUGGESTIONS = 3
ENOUGH = matching.CANDIDATE_MIN  # higher than search's: a suggestion nobody asked for has to be likely

_NEGATED = re.compile(r'~\s*(\([^)]*\)|#\w+[:<>=]+"[^"]*"|"[^"]*"|\S+)')
_NAMED = re.compile(r'#(?:title|author):("[^"]*"|\S+)')  # these say words; other #terms and @lists filter
_FILTER = re.compile(r'[#@][\w-]+(?:[:<>=]+(?:"[^"]*"|[^\s()|&]*))?')


@dataclass(frozen=True)
class Suggestion:
    book: Book
    title: str  # the book's, or the matched work's
    in_volume: str  # the title of the book a matched work is in; "" for a book
    state: str  # one of `book_status.OWNERSHIP_STATES`
    read: bool
    rating: int | None


def words_of(search: str) -> str:
    """The words a search asks for: plain ones, phrases, `#title:` and `#author:`; no filters, lists or negations."""
    kept = _NEGATED.sub(" ", search)
    kept = _NAMED.sub(r" \1 ", kept)
    kept = _FILTER.sub(" ", kept)
    return " ".join(re.sub(r'["()|&~]', " ", kept).split())


def for_search(reader: int | None, search: str) -> list[Suggestion]:
    words = words_of(search)
    if not words:
        return []
    library = Library(reader)
    return _shown(library, library.index.search(words, SUGGESTIONS, minimum=ENOUGH))


def for_title(reader: int | None, author: str, title: str) -> list[Suggestion]:
    if not title.strip():
        return []
    library = Library(reader)
    return _shown(library, library.index.lookup(author, title, SUGGESTIONS, minimum=ENOUGH))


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
