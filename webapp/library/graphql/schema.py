import builtins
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
from .types import Book, List, Review, Work, reader_of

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
        info: strawberry.Info,
        search: str | None = None,
        owned: bool | None = None,
        sold: bool | None = None,
        read: bool | None = None,
        list: str | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> list[Book]:
        """Books matching a library search string (e.g. `#own @fiction`) and filters.

        `list` is a slug of one of the caller's lists; reading terms and `read` are the caller's own.
        """
        own = reader_of(info)
        qs = models.Book.objects.search(search or "", own)
        if owned is not None:
            qs = qs.filter(owned_q()) if owned else qs.exclude(owned_q())
        if sold is not None:
            qs = qs.filter(sold_q()) if sold else qs.exclude(sold_q())
        if read is not None:
            reviewed = models.Review.objects.of(own).values("book_id")
            qs = qs.filter(pk__in=reviewed) if read else qs.exclude(pk__in=reviewed)
        if list:
            qs = qs.filter(
                pk__in=models.ListAssignment.objects.filter(list__slug=list, list__user_id=own or 0).values("book_id")
            )
        return t.cast(builtins.list[Book], paginate(qs.distinct(), limit, offset))

    @strawberry_django.field
    def book(self, id: strawberry.ID) -> Book | None:
        return t.cast(Book | None, models.Book.objects.filter(pk=id).first())

    @strawberry_django.field
    def reviews(
        self,
        info: strawberry.Info,
        book_id: strawberry.ID | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> list[Review]:
        qs = models.Review.objects.of(reader_of(info)).order_by("pk")
        if book_id is not None:
            qs = qs.filter(book_id=book_id)
        return t.cast(list[Review], paginate(qs, limit, offset))

    @strawberry_django.field
    def works(
        self,
        book_id: strawberry.ID | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> list[Work]:
        qs = models.Work.objects.order_by("pk")
        if book_id is not None:
            qs = qs.filter(book_id=book_id)
        return t.cast(list[Work], paginate(qs, limit, offset))

    @strawberry_django.field
    def lists(self, info: strawberry.Info, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0) -> list[List]:
        return t.cast(list[List], paginate(models.List.objects.of(reader_of(info)).order_by("pk"), limit, offset))

    @strawberry_django.field
    def list(self, info: strawberry.Info, slug: str) -> List | None:
        return t.cast(List | None, models.List.objects.of(reader_of(info)).filter(slug=slug).first())


extensions: list[t.Any] = [
    DjangoOptimizerExtension,
    QueryDepthLimiter(max_depth=MAX_QUERY_DEPTH),
    MaxAliasesLimiter(max_alias_count=MAX_QUERY_ALIASES),
    MaxTokensLimiter(max_token_count=MAX_QUERY_TOKENS),
]
if not settings.DEVELOPMENT:
    extensions.append(DisableIntrospection)

schema = strawberry.Schema(query=Query, extensions=extensions)
