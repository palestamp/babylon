from django.db.models import Prefetch

from library.models import Book, ListAssignment, SearchBookQuerySet


def listing_queryset(search: str | None, reader: int | None) -> SearchBookQuerySet:
    """Books matching `search` for the library page, with covers and `reader`'s lists prefetched (see
    `library.access.reader`)."""
    books: SearchBookQuerySet = Book.objects.search(search, reader)
    assignments = ListAssignment.objects.select_related("list").order_by("list__name")
    assignments = assignments.filter(list__user_id=reader) if reader is not None else assignments.none()
    return books.with_cover().prefetch_related(Prefetch("list_assignments", queryset=assignments))
