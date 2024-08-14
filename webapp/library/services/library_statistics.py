import collections

from django.db.models import Count, Sum, Max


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

    def tags(self):
        counter = collections.Counter()
        for book in self.books_query.all().only("description"):
            counter.update(book.tags())

        return counter.most_common()

    def prices(self):
        return self.books_query.annotate(
            latest=Max("priceupdate__timestamp")
        ).aggregate(min_total_lib_price=Sum("priceupdate__min_price"))
