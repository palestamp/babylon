from datetime import datetime, timezone
from statistics import mean


from ..models import Book, PriceUpdate
from ..populate.populate_ai import AIBookInfoProvider


class PriceUpdater:
    def update_price(self, book: Book):
        pl = AIBookInfoProvider().get_book_price_list(book.isbn)
        if not pl or not pl.prices:
            return False

        total_prices = [p.book_price + p.shipping_cost for p in pl.prices]
        pu = PriceUpdate(
            book=book,
            timestamp=datetime.now(timezone.utc),
            min_price=min(total_prices),
            avg_price=mean(total_prices),
        )
        pu.save()

        return True
