from dataclasses import dataclass
from typing import Optional

from ..models import Book


@dataclass
class BookStatus:
    """Where a book stands for the owner: shelf state, read state and rating."""

    ownership: str  # "owned" | "sold" | "not owned"
    is_read: bool
    rating: Optional[int]  # average of the rated reviews, rounded to whole stars


def get_book_status(book: Book) -> BookStatus:
    """Uses `book.reviews.all()`, so prefetch `reviews` to avoid extra queries."""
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
        rating=round(sum(ratings) / len(ratings)) if ratings else None,
    )
