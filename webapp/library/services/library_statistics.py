from django.db.models import Avg, F, Count, Sum, Min, Max
from django.db.models.functions import TruncMonth

from ..models import Book, PriceUpdate


class LibraryStatistics:
    def __init__(self, avg_pages_per_year=6000.0):
        self.avg_pages_per_year = float(avg_pages_per_year)

    def counts(self):
        return Book.objects.aggregate(
            books_count=Count("*"),
            pages_count=Sum("number_of_pages"),
            years_to_finish=Sum("number_of_pages") / self.avg_pages_per_year,
            total_lib_cost=Sum("purchase_price"),
        )

    def prices(self):
        return (
            PriceUpdate.objects.values("book")
            .annotate(latest=Max("timestamp"))
            .annotate(min_price=Min(F("price__book_price")))
            .aggregate(min_total_lib_price=Sum("min_price"))
        )

    def costs_per_month(self):
        return (
            Book.objects.filter(purchase_date__isnull=False)
            .annotate(month=TruncMonth("purchase_date"))
            .values("month")
            .annotate(spent=Sum("purchase_price"))
            .order_by("month")
        )
