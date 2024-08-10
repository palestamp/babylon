from dataclasses import dataclass
from datetime import datetime, timezone, date, time
import typing as t

from django.db.models import Avg, F, Min


from ..models import Book, PriceUpdate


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
class BookPriceUpdateEvent(BookEvent):
    book_id: int
    price_update_id: int
    timestamp: datetime
    min_price: int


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
    read_date: date

    @property
    def ts(self):
        return self.read_date


class BookEventsReader:
    def get_events(self, book: Book):

        book_events: t.List[BookPriceUpdateEvent | BookPurchaseEvent] = [
            BookPriceUpdateEvent(
                book_id=book.pk,
                price_update_id=pu.pk,
                min_price=pu.min_price,  # type: ignore
                timestamp=pu.timestamp,
            )
            for pu in PriceUpdate.objects.filter(book__id=book.pk)
        ]

        if book.has_purchase_info():
            book_events.append(
                BookPurchaseEvent(
                    book_id=book.pk,
                    purchase_date=datetime.combine(
                        book.purchase_date, time.min, timezone.utc  # type: ignore
                    ),
                    purchase_price=book.purchase_price,  # type: ignore
                )
            )

        if book.read_date:
            book_events.append(
                BookReadEvent(
                    book_id=book.pk,
                    read_date=datetime.combine(
                        book.read_date, time.min, timezone.utc  # type: ignore
                    ),
                )
            )

        book_events.sort(key=lambda event: event.ts, reverse=True)
        return book_events
