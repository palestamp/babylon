from datetime import datetime, timezone

from django.db import transaction


from ..models import Book, Price, PriceUpdate
from ..populate import BookInfoProvider


class PriceUpdater:
    def update_price(self, book: Book):
        pl = BookInfoProvider().get_book_price_list(book.isbn)
        if not pl or not pl.prices:
            return False

        with transaction.atomic():
            pu = PriceUpdate(
                book=book,
                timestamp=datetime.now(timezone.utc),
            )
            pu.save()

            for p in pl.prices:
                price = Price(
                    price_update=pu,
                    distributor=p.distributor,
                    book_price=p.book_price,
                    shipping_cost=p.shipping_cost,
                )
                price.save()

        return True
