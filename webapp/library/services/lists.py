from typing import Iterable, Sequence

from django.db import transaction
from django.db.models import Count, Prefetch

from library.models import IMAGE_BLOBS, List, ListAssignment


COVERS_PER_LIST = 4


def lists_with_covers() -> Sequence[List]:
    """All lists, biggest first, with `book_count` and `covers`: the first few books in list order."""
    lists = list(
        List.objects.annotate(book_count=Count("assignments"))
        .order_by("-book_count", "name")
        .prefetch_related(
            Prefetch(
                "assignments",
                queryset=ListAssignment.objects.select_related("book", "book__book_image").defer(*IMAGE_BLOBS).order_by("rank"),
                to_attr="cover_assignments",
            )
        )
    )
    for list_ in lists:
        list_.covers = [a.book for a in list_.cover_assignments[:COVERS_PER_LIST]]  # type: ignore[attr-defined]
    return lists


def create_list(name: str) -> List:
    return List.objects.create(name=name.strip())


@transaction.atomic
def add_books(list_: List, book_ids: Iterable[int]) -> int:
    """Append books to the bottom of the list, skipping ones already in it.

    Returns the number of books actually added.
    """
    existing = set(list_.assignments.values_list("book_id", flat=True))
    added = 0
    for book_id in book_ids:
        if book_id in existing:
            continue
        ListAssignment.objects.add_to_bottom(list=list_, book_id=book_id)
        existing.add(book_id)
        added += 1
    return added


def remove_book(list_: List, book_id: int) -> None:
    list_.assignments.filter(book_id=book_id).delete()


@transaction.atomic
def move_book(
    list_: List,
    book_id: int,
    before_id: int | None = None,
    after_id: int | None = None,
) -> None:
    """Move a book relative to a neighbour. Exactly one of before_id/after_id is required."""
    if (before_id is None) == (after_id is None):
        raise ValueError("exactly one of before_id or after_id must be given")

    assignments = list_.assignments
    moved = assignments.get(book_id=book_id)
    if before_id is not None:
        moved.place_before(assignments.get(book_id=before_id))
    else:
        moved.place_after(assignments.get(book_id=after_id))


def assignments_with_other_lists(list_: List) -> list[ListAssignment]:
    """The list's assignments in order, each with `other_lists`: the other
    lists (by name) that its book is also in. One extra query for all books."""
    assignments = list(list_.ordered_assignments())

    others: dict[int, list[List]] = {}
    memberships = (
        ListAssignment.objects.filter(book_id__in=[a.book_id for a in assignments])
        .exclude(list=list_)
        .select_related("list")
        .order_by("list__name")
    )
    for membership in memberships:
        others.setdefault(membership.book_id, []).append(membership.list)

    for assignment in assignments:
        assignment.other_lists = others.get(assignment.book_id, [])  # type: ignore[attr-defined]
    return assignments

