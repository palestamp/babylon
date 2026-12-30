from collections.abc import Iterable

from django.db.models import Prefetch

from library.models import Book, ListAssignment, SearchBookQuerySet


def listing_queryset(search: str | None, reader: int | None) -> SearchBookQuerySet:
    """Books matching `search` for the library page, with covers and `reader`'s lists prefetched (see
    `library.access.reader`)."""
    books: SearchBookQuerySet = Book.objects.search(search, reader)
    assignments = ListAssignment.objects.select_related("list").order_by("list__name")
    assignments = assignments.filter(list__user_id=reader) if reader is not None else assignments.none()
    return books.with_cover().prefetch_related(Prefetch("list_assignments", queryset=assignments))


def add_snippets(books: Iterable[Book], search: str | None) -> None:
    """Set `search_snippet` on the books of one page: the part of each description that the search's words found."""
    search_service = SearchBookQuerySet.search_service
    match = search_service.text_match(search)
    if not match:
        return
    books = list(books)
    snippets = search_service.fts_snippets(match, [book.pk for book in books])
    for book in books:
        book.search_snippet = snippets.get(book.pk)  # type: ignore[attr-defined]  # read by the card's template
