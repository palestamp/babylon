from dataclasses import dataclass
from datetime import datetime, timezone, date, time


from django.db.models import Avg, F, Min


from ..models import Book, Price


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
    price_update_identifier: int
    timestamp: datetime
    min_price: int
    avg_price: int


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


class BookEventsReader:
    def get_events(self, book: Book):

        book_events = [
            BookPriceUpdateEvent(
                book_id=book.id,
                **s,
            )
            for s in Price.objects.select_related("price_update")
            .filter(price_update__book__id=book.id)
            .values(
                price_update_identifier=F("price_update__id"),
                timestamp=F("price_update__timestamp"),
            )
            .annotate(
                min_price=Min(F("book_price") + F("shipping_cost")),
                avg_price=Avg(F("book_price") + F("shipping_cost")),
            )
        ]

        if book.has_purchase_info():
            book_events.append(
                BookPurchaseEvent(
                    book_id=book.id,
                    purchase_date=datetime.combine(
                        book.purchase_date, time.min, timezone.utc
                    ),
                    purchase_price=book.purchase_price,
                )
            )

        book_events.sort(key=lambda event: event.ts, reverse=True)
        return book_events
