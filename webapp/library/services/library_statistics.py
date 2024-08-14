from django.db.models import Avg, F, Count, Sum, Min, Max
from django.db.models.functions import TruncMonth

from ..models import Book, PriceUpdate


class LibraryStatistics:
    def __init__(self, books_query, avg_pages_per_year=6000.0):
        self.avg_pages_per_year = float(avg_pages_per_year)
        self.books_query = books_query

    def counts(self):
        return self.books_query.aggregate(
            books_count=Count("*"),
            pages_count=Sum("number_of_pages"),
            years_to_finish=Sum("number_of_pages") / self.avg_pages_per_year,
            total_lib_cost=Sum("purchase_price"),
        )

    def prices(self):
        return self.books_query.annotate(
            latest=Max("priceupdate__timestamp")
        ).aggregate(min_total_lib_price=Sum("priceupdate__min_price"))
