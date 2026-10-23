from django.db.models import Prefetch

from library.models import Book, ListAssignment, SearchBookQuerySet


def listing_queryset(search: str | None) -> SearchBookQuerySet:
    """Books matching `search` for the library page, with covers and their lists prefetched."""
    books: SearchBookQuerySet = Book.objects.search(search)
    return books.with_cover().prefetch_related(
        Prefetch(
            "list_assignments",
            queryset=ListAssignment.objects.select_related("list").order_by("list__name"),
        )
    )
