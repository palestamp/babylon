from dataclasses import dataclass
from datetime import datetime, timezone, date, time
import typing as t

from ..models import Book


class BookEvent:
    @property
    def type_name(self) -> str:
        return self.__class__.__name__

    @property
    def ts(self) -> date:
        raise NotImplementedError


@dataclass
class BookPurchaseEvent(BookEvent):
    book_id: int
    purchase_date: date
    purchase_price: int

    @property
    def ts(self) -> date:
        return self.purchase_date


@dataclass
class BookReadEvent(BookEvent):
    book_id: int
    review_id: int
    read_date: date
    rating: t.Optional[int] = None
    review_text: t.Optional[str] = None

    @property
    def ts(self) -> date:
        return self.read_date


@dataclass
class BookSoldEvent(BookEvent):
    book_id: int
    sale_date: date
    sale_price: int
    purchase_price: t.Optional[int] = None

    @property
    def ts(self) -> date:
        return self.sale_date


def get_book_events(book: Book) -> t.List[BookPurchaseEvent | BookReadEvent | BookSoldEvent]:
    book_events: t.List[BookPurchaseEvent | BookReadEvent | BookSoldEvent] = []

    purchase_date, purchase_price = book.purchase_date, book.purchase_price
    if purchase_date and purchase_price:
        book_events.append(
            BookPurchaseEvent(
                book_id=book.pk,
                purchase_date=datetime.combine(purchase_date, time.min, timezone.utc),
                purchase_price=purchase_price,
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

    if book.sale_date:
        book_events.append(
            BookSoldEvent(
                book_id=book.pk,
                sale_date=datetime.combine(book.sale_date, time.min, timezone.utc),
                sale_price=book.sale_price or 0,
                purchase_price=book.purchase_price,
            )
        )

    book_events.sort(key=lambda event: event.ts, reverse=True)
    return book_events
