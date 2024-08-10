import logging

from django.db.models import Q

from ..models import Book


logger = logging.getLogger(__name__)


class BookSearch:
    def query(self, qs):
        qs = qs or ""
        parts = filter(None, qs.split())

        query = Q()
        order_by = "title"
        for part in parts:
            if part == "#read":
                query &= Q(read_date__isnull=False)
                order_by = "-read_date"
            elif part == "#!read":
                query &= Q(read_date__isnull=True)
            elif part == "#own":
                query &= Q(purchase_date__isnull=False)
            elif part == "#!own":
                query &= Q(purchase_date__isnull=True)
            elif part == "#en":
                query &= Q(language_code="en")
            elif part == "#ru":
                query &= Q(language_code="ru")
            elif part.startswith("#!"):
                part = part.replace("!", "")

                query &= ~(
                    Q(title__icontains=part)
                    | Q(description__icontains=part)
                    | Q(author__icontains=part)
                )
            else:
                query &= (
                    Q(title__icontains=part)
                    | Q(description__icontains=part)
                    | Q(author__icontains=part)
                )

        out = Book.objects.filter(query).order_by(order_by)
        logger.debug("search-query: %s", out.query.__str__())
        return out
