from dataclasses import dataclass
from datetime import UTC, date, datetime, time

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
    purchase_price: int | None  # cents; 0 for a gift, None when unknown

    @property
    def ts(self) -> date:
        return self.purchase_date


@dataclass
class BookReadEvent(BookEvent):
    book_id: int
    review_id: int
    read_date: date
    rating: int | None = None
    review_text: str | None = None

    @property
    def ts(self) -> date:
        return self.read_date


@dataclass
class BookSoldEvent(BookEvent):
    book_id: int
    sale_date: date
    sale_price: int
    purchase_price: int | None = None

    @property
    def ts(self) -> date:
        return self.sale_date


def get_book_events(book: Book) -> list[BookPurchaseEvent | BookReadEvent | BookSoldEvent]:
    book_events: list[BookPurchaseEvent | BookReadEvent | BookSoldEvent] = []

    purchase_date, purchase_price = book.purchase_date, book.purchase_price
    if purchase_date:
        book_events.append(
            BookPurchaseEvent(
                book_id=book.pk,
                purchase_date=datetime.combine(purchase_date, time.min, UTC),
                purchase_price=purchase_price,
            )
        )

    book_events.extend(
        BookReadEvent(
            book_id=book.pk,
            review_id=review.pk,
            read_date=datetime.combine(review.date_read, time.min, UTC),
            rating=review.rating,
            review_text=review.review,
        )
        for review in book.reviews.all()
    )

    if book.sale_date:
        book_events.append(
            BookSoldEvent(
                book_id=book.pk,
                sale_date=datetime.combine(book.sale_date, time.min, UTC),
                sale_price=book.sale_price or 0,
                purchase_price=book.purchase_price,
            )
        )

    book_events.sort(key=lambda event: event.ts, reverse=True)
    return book_events
