import typing as t

import strawberry
import strawberry_django
from strawberry_django.optimizer import DjangoOptimizerExtension

from .. import models
from ..ownership import owned_q, sold_q
from .types import Book, List, Review, Work


@strawberry.type
class Query:
    @strawberry_django.field
    def books(
        self,
        search: t.Optional[str] = None,
        owned: t.Optional[bool] = None,
        sold: t.Optional[bool] = None,
        read: t.Optional[bool] = None,
        list: t.Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> t.List[Book]:
        """Books matching a library search string (e.g. `#own @fiction`) and filters.

        `list` is a list slug. Filters are applied after the search because
        `Book.objects.search` builds a fresh queryset.
        """
        qs = models.Book.objects.search(search or "")
        if owned is not None:
            qs = qs.filter(owned_q()) if owned else qs.exclude(owned_q())
        if sold is not None:
            qs = qs.filter(sold_q()) if sold else qs.exclude(sold_q())
        if read is not None:
            qs = qs.filter(reviews__isnull=not read)
        if list:
            qs = qs.filter(list_assignments__list__slug=list)
        return qs.distinct()[offset : offset + max(0, min(limit, 500))]  # type: ignore[return-value]

    @strawberry_django.field
    def book(self, id: strawberry.ID) -> t.Optional[Book]:
        return models.Book.objects.filter(pk=id).first()  # type: ignore[return-value]

    @strawberry_django.field
    def reviews(self, book_id: t.Optional[strawberry.ID] = None) -> t.List[Review]:
        qs = models.Review.objects.all()
        if book_id is not None:
            qs = qs.filter(book_id=book_id)
        return qs  # type: ignore[return-value]

    @strawberry_django.field
    def works(self, book_id: t.Optional[strawberry.ID] = None) -> t.List[Work]:
        qs = models.Work.objects.all()
        if book_id is not None:
            qs = qs.filter(book_id=book_id)
        return qs  # type: ignore[return-value]

    @strawberry_django.field
    def lists(self) -> t.List[List]:
        return models.List.objects.all()  # type: ignore[return-value]

    @strawberry_django.field
    def list(self, slug: str) -> t.Optional[List]:
        return models.List.objects.filter(slug=slug).first()  # type: ignore[return-value]


schema = strawberry.Schema(query=Query, extensions=[DjangoOptimizerExtension])
