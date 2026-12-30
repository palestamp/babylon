from dataclasses import dataclass

from django.db.models import Case, CharField, Exists, OuterRef, Value, When

from ..models import Book, Review
from ..ownership import owned_q, sold_q

# What the library knows about a book's place in a reader's life, in the order checked:
# sold books are "given away" (they stay in the library but left the shelf), "owned" is on the
# shelf, "read-not-owned" was read (by that reader) but never bought, "wanted" was neither.
OWNERSHIP_STATES = ("owned", "given away", "read-not-owned", "wanted")


@dataclass
class BookStatus:
    """Where a book stands for the owner: shelf state, read state and rating."""

    ownership: str  # "owned" | "sold" | "not owned"
    is_read: bool
    is_started: bool  # some of its works were read, the book as a whole wasn't
    rating: int | None  # average of the rated reviews, rounded to whole stars


def get_book_status(book: Book, works_read: int = 0) -> BookStatus:
    """Uses `book.reviews.all()`: prefetch one reader's `reviews` (it is their status); `works_read` is how many of
    its works they read."""
    reviews = list(book.reviews.all())
    ratings = [r.rating for r in reviews if r.rating]
    if book.is_sold():
        ownership = "sold"
    elif book.is_owned():
        ownership = "owned"
    else:
        ownership = "not owned"
    return BookStatus(
        ownership=ownership,
        is_read=bool(reviews),
        is_started=bool(works_read) and not reviews,
        rating=round(sum(ratings) / len(ratings)) if ratings else None,
    )


def ownership_state_expr(reader: int | None) -> Case:
    """SQL expression for the ownership state (see `OWNERSHIP_STATES`) for `reader` (see `library.access.reader`),
    to annotate or filter books with."""
    has_reviews = Exists(Review.objects.of(reader).filter(book=OuterRef("pk")))
    return Case(
        When(sold_q(), then=Value("given away")),
        When(owned_q(), then=Value("owned")),
        When(has_reviews, then=Value("read-not-owned")),
        default=Value("wanted"),
        output_field=CharField(),
    )
