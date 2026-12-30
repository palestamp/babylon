"""What happened to each purchased book, loaded once and shared by the stats.

The rules about when a book is owned, unread or has left the backlog live
here, so the different stats can't drift apart on them. Statuses at a given
day are answered by methods on BookLifecycle; the stats only aggregate.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from ..models import Book, Review
from ..ownership import purchased_q


@dataclass(frozen=True)
class BookLifecycle:
    book_id: int
    purchased: date
    purchase_price: int | None  # cents
    sold: date | None
    sale_price: int | None  # cents
    pages: int | None
    reads: tuple[date, ...] = ()  # every review date, oldest first
    title: str = ""

    @property
    def is_owned(self) -> bool:
        return self.sold is None

    @property
    def is_read(self) -> bool:
        return bool(self.reads)

    @property
    def first_read(self) -> date | None:
        return self.reads[0] if self.reads else None

    @property
    def left_by_sale(self) -> bool:
        """Sold before it was ever read (a same-day read counts as read)."""
        return self.sold is not None and (self.first_read is None or self.first_read > self.sold)

    @property
    def left_backlog_on(self) -> date | None:
        """The day the book stopped being "unread and on the shelf".

        That is its first read or its sale, whichever came first; a read
        after the sale doesn't touch the backlog. A book read before it was
        bought is never unread: it leaves on the day it came.
        """
        left = self.sold if self.left_by_sale else self.first_read
        return None if left is None else max(left, self.purchased)

    def owned_on(self, day: date) -> bool:
        """On the shelf at the end of `day`: bought by then and not sold yet."""
        return self.purchased <= day and (self.sold is None or self.sold > day)

    def unread_on(self, day: date) -> bool:
        """Bought by `day` and neither read nor sold yet."""
        if self.purchased > day:
            return False
        left = self.left_backlog_on
        return left is None or left > day


def load_lifecycles(reader: int | None) -> list[BookLifecycle]:
    """One BookLifecycle per purchased book (sold or not), with `reader`'s reads, in two queries."""
    reads: dict[int, list[date]] = defaultdict(list)
    review_rows = (
        Review.objects.of(reader)
        .filter(purchased_q("book__"))
        .order_by("date_read")
        .values_list("book_id", "date_read")
    )
    for book_id, date_read in review_rows:
        reads[book_id].append(date_read)

    return [
        BookLifecycle(
            title=title or "",
            book_id=pk,
            purchased=purchased,
            purchase_price=price,
            sold=sold,
            sale_price=sale_price,
            pages=pages,
            reads=tuple(reads.get(pk, ())),
        )
        for pk, title, purchased, price, sold, sale_price, pages in Book.objects.purchased()
        .order_by("purchase_date", "pk")
        .values_list(
            "pk",
            "title",
            "purchase_date",
            "purchase_price",
            "sale_date",
            "sale_price",
            "number_of_pages",
        )
        if purchased is not None  # always true: purchased() filters on purchase_date
    ]
