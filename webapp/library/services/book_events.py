from dataclasses import dataclass
from datetime import datetime, timezone, date, time
import typing as t

from ..models import Book


class BookEvent:
    @property
    def type_name(self):
        return self.__class__.__name__

    @property
    def ts(self):
        return self.timestamp

    @property
    def p(self):
        return self.min_price


@dataclass
class BookPurchaseEvent(BookEvent):
    book_id: int
    purchase_date: date
    purchase_price: int

    @property
    def ts(self):
        return self.purchase_date

    @property
    def p(self):
        return self.purchase_price


@dataclass
class BookReadEvent(BookEvent):
    book_id: int
    review_id: int
    read_date: date
    rating: t.Optional[int] = None
    review_text: t.Optional[str] = None

    @property
    def ts(self):
        return self.read_date


def get_book_events(book: Book):
    book_events: t.List[BookPurchaseEvent | BookReadEvent] = []

    if book.has_purchase_info():
        book_events.append(
            BookPurchaseEvent(
                book_id=book.pk,
                purchase_date=datetime.combine(
                    book.purchase_date,
                    time.min,
                    timezone.utc,  # type: ignore
                ),
                purchase_price=book.purchase_price,  # type: ignore
            )
        )

    for review in book.reviews.all():
        book_events.append(
            BookReadEvent(
                book_id=book.pk,
                review_id=review.pk,
                read_date=datetime.combine(review.date_read, time.min, timezone.utc),
                rating=review.rating,
                review_text=review.review,
            )
        )

    book_events.sort(key=lambda event: event.ts, reverse=True)
    return book_events
