import logging
from collections.abc import Iterable, Sequence

from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django_lexorank.lexorank import LexoRank

from library.models import Book, List, ListAssignment, defer_cover_blobs

logger = logging.getLogger(__name__)


COVERS_PER_LIST = 4


def lists_with_covers() -> Sequence[List]:
    """All lists, biggest first, with `book_count`, `read_count` (books with a review) and `covers`: the first few books in list order."""
    lists = list(
        List.objects.annotate(
            book_count=Count("assignments", distinct=True),
            read_count=Count("assignments", filter=Q(assignments__book__reviews__isnull=False), distinct=True),
        )
        .order_by("-book_count", "name")
        .prefetch_related(
            Prefetch(
                "assignments",
                queryset=ListAssignment.objects.select_related("book", "book__book_image")
                .defer(*defer_cover_blobs("book__book_image"))
                .order_by("rank"),
                to_attr="cover_assignments",
            )
        )
    )
    for list_ in lists:
        list_.covers = [a.book for a in list_.cover_assignments[:COVERS_PER_LIST]]
    return lists


def create_list(name: str) -> List:
    return List.objects.create(name=name.strip())


def rename_list(list_: List, name: str) -> None:
    list_.name = name
    list_.save(update_fields=["name"])


def existing_book_ids(requested: Iterable[int]) -> list[int]:
    """The distinct ids from `requested` that are books, in the requested order."""
    unique = list(dict.fromkeys(requested))
    found = set(Book.objects.filter(pk__in=unique).values_list("pk", flat=True))
    return [i for i in unique if i in found]


def refresh_embeddings(book_ids: Iterable[int]) -> None:
    """Re-embed books whose lists changed (list names are part of the embedded text).

    Books whose embedded text is unchanged are skipped by the embedder; failures
    are logged and never block the list edit.
    """
    from library.services.book_embedder import BookEmbedder  # noqa: PLC0415 - avoids a services import cycle

    try:
        BookEmbedder().generate_embeddings_batch(list(Book.objects.filter(pk__in=list(book_ids))))
    except Exception:
        logger.exception("failed to refresh embeddings after a list change")


def add_books(list_: List, book_ids: Iterable[int]) -> int:
    """Append books to the bottom of the list, skipping ones already in it.

    Returns the number of books actually added.
    """
    with transaction.atomic():
        ranked = list(list_.assignments.order_by("rank").values_list("book_id", "rank"))
        existing = {book_id for book_id, _ in ranked}
        last_rank = ranked[-1][1] if ranked else None
        added_ids: list[int] = []
        new_assignments = []
        for book_id in dict.fromkeys(book_ids):
            if book_id in existing:
                continue
            # The rank add_to_bottom would give, chained in memory
            last_rank = LexoRank.get_lexorank_in_between(
                previous_rank=last_rank,
                next_rank=None,
                objects_count=len(ranked) + len(added_ids),
            )
            new_assignments.append(ListAssignment(list=list_, book_id=book_id, rank=last_rank))
            added_ids.append(book_id)
        ListAssignment.objects.bulk_create(new_assignments)
    refresh_embeddings(added_ids)
    return len(added_ids)


def remove_book(list_: List, book_id: int) -> None:
    list_.assignments.filter(book_id=book_id).delete()
    refresh_embeddings([book_id])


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
        assignment.other_lists = others.get(assignment.book_id, [])
    return assignments
