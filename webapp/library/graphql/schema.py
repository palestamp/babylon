import typing as t

import strawberry
import strawberry_django
from django.conf import settings
from django.db.models import Model, QuerySet
from strawberry.extensions import (
    DisableIntrospection,
    MaxAliasesLimiter,
    MaxTokensLimiter,
    QueryDepthLimiter,
)
from strawberry_django.optimizer import DjangoOptimizerExtension

from .. import models
from ..ownership import owned_q, sold_q
from .types import Book, List, Review, Work


_M = t.TypeVar("_M", bound=Model)

MAX_PAGE_SIZE = 500
DEFAULT_PAGE_SIZE = 100
MAX_QUERY_DEPTH = 7
MAX_QUERY_ALIASES = 15
MAX_QUERY_TOKENS = 2000


def paginate(qs: QuerySet[_M], limit: int, offset: int) -> QuerySet[_M]:
    """Slice a queryset to a page; `limit` is clamped to [0, MAX_PAGE_SIZE]."""
    offset = max(0, offset)
    return qs[offset : offset + max(0, min(limit, MAX_PAGE_SIZE))]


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
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> t.List[Book]:
        """Books matching a library search string (e.g. `#own @fiction`) and filters.

        `list` is a list slug.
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
        return t.cast(t.List[Book], paginate(qs.distinct(), limit, offset))

    @strawberry_django.field
    def book(self, id: strawberry.ID) -> t.Optional[Book]:
        return t.cast(t.Optional[Book], models.Book.objects.filter(pk=id).first())

    @strawberry_django.field
    def reviews(
        self,
        book_id: t.Optional[strawberry.ID] = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> t.List[Review]:
        qs = models.Review.objects.order_by("pk")
        if book_id is not None:
            qs = qs.filter(book_id=book_id)
        return t.cast(t.List[Review], paginate(qs, limit, offset))

    @strawberry_django.field
    def works(
        self,
        book_id: t.Optional[strawberry.ID] = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> t.List[Work]:
        qs = models.Work.objects.order_by("pk")
        if book_id is not None:
            qs = qs.filter(book_id=book_id)
        return t.cast(t.List[Work], paginate(qs, limit, offset))

    @strawberry_django.field
    def lists(self, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0) -> t.List[List]:
        return t.cast(t.List[List], paginate(models.List.objects.order_by("pk"), limit, offset))

    @strawberry_django.field
    def list(self, slug: str) -> t.Optional[List]:
        return t.cast(t.Optional[List], models.List.objects.filter(slug=slug).first())


extensions: list[t.Any] = [
    DjangoOptimizerExtension,
    QueryDepthLimiter(max_depth=MAX_QUERY_DEPTH),
    MaxAliasesLimiter(max_alias_count=MAX_QUERY_ALIASES),
    MaxTokensLimiter(max_token_count=MAX_QUERY_TOKENS),
]
if not settings.DEVELOPMENT:
    extensions.append(DisableIntrospection)

schema = strawberry.Schema(query=Query, extensions=extensions)
