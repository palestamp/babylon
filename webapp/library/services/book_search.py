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
        sort_field = None
        sort_direction = "desc"

        for part in parts:
            if part == "#read":
                query &= Q(read_date__isnull=False)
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
            elif part == "#by:read":
                sort_field = "read_date"
                query &= Q(read_date__isnull=False)
            elif part == "#by:bought":
                sort_field = "purchase_date"
            elif part == "#by:year":
                sort_field = "first_publish_year"
            elif part == "#by:title":
                sort_field = "title"
            elif part == "#asc":
                sort_direction = "asc"
            elif part == "#desc":
                sort_direction = "desc"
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

        # Apply sorting based on field and direction
        if sort_field:
            if sort_direction == "asc" or (
                sort_field == "title" and sort_direction == "desc"
            ):
                order_by = sort_field
            else:
                order_by = f"-{sort_field}"

        out = Book.objects.filter(query).order_by(order_by)
        logger.debug("search-query: %s", out.query.__str__())
        return out
