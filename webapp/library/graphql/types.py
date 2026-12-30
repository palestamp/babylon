import datetime as dt
import typing as t

import strawberry
import strawberry_django
from django.db.models import Prefetch, prefetch_related_objects
from strawberry_django.optimizer import optimize

from .. import models
from ..access import reader

# Resolvers receive the Django model instance as `root` and return model
# instances for fields declared as the strawberry types below; `t.cast` bridges
# the two (strawberry_django maps them at runtime).
#
# Reading data (reviews, work reads, lists) is the caller's own: every relation is prefetched whole and filtered
# here by `reader_of(info)`, so one prefetch serves every field that reads it.


def reader_of(info: strawberry.Info) -> int | None:
    """Whose reading data the query sees: the caller's (`info.context.request.user`), see `library.access.reader`."""
    request = getattr(info.context, "request", None)
    return reader(getattr(request, "user", None))


def _reviews(root: models.Book, info: strawberry.Info) -> list[models.Review]:
    own = reader_of(info)
    return [r for r in root.reviews.all() if own is not None and r.user_id == own]


@strawberry_django.type(models.Review, fields=["id", "date_read", "rating", "review", "created_at", "updated_at"])
class Review:
    book: "Book"


@strawberry_django.type(models.Work, fields=["id", "title", "number_of_pages"])
class Work:
    book: "Book"

    @strawberry_django.field(prefetch_related=["reads"])
    def read(root: models.Work, info: strawberry.Info) -> bool:
        own = reader_of(info)
        return any(r.user_id == own for r in root.reads.all())

    @strawberry_django.field(prefetch_related=["reads"])
    def date_read(root: models.Work, info: strawberry.Info) -> dt.date | None:
        own = reader_of(info)
        return next((r.date_read for r in root.reads.all() if r.user_id == own), None)


def _ranked_books(info: strawberry.Info) -> Prefetch[t.Any]:
    """The lists' books in list order, with whatever the query asks of a book: a constant number of queries for all
    the lists together. `info` is the `books` field's."""
    books = optimize(models.Book.objects.all(), info)
    assignments = models.ListAssignment.objects.order_by("rank").prefetch_related(Prefetch("book", books))
    return Prefetch("assignments", assignments, to_attr="ranked_assignments")


@strawberry_django.type(models.List, fields=["id", "name", "slug", "created_at"])
class List:
    @strawberry_django.field(prefetch_related=[_ranked_books])
    def books(root: models.List, info: strawberry.Info) -> list["Book"]:
        if not hasattr(root, "ranked_assignments"):  # a single list, or a book's: not loaded by the optimizer
            prefetch_related_objects([root], _ranked_books(info))
        return t.cast("list[Book]", [a.book for a in root.ranked_assignments])


@strawberry_django.type(
    models.BookRecommendation,
    fields=["id", "similarity_score", "recommendation_type", "created_at"],
)
class Recommendation:
    recommended_book: "Book"


@strawberry_django.type(
    models.Book,
    fields=[
        "id",
        "isbn",
        "title",
        "description",
        "author",
        "publisher",
        "publish_year",
        "first_publish_year",
        "language_code",
        "number_of_pages",
        "goodreads_id",
        "image_link",
        "purchase_date",
        "purchase_price",
        "sale_date",
        "sale_price",
        "updated_at",
    ],
)
class Book:
    works: list[Work]

    @strawberry_django.field(prefetch_related=["reviews"])
    def reviews(root: models.Book, info: strawberry.Info) -> list[Review]:
        return t.cast("list[Review]", _reviews(root, info))

    @strawberry_django.field(
        prefetch_related=[Prefetch("list_assignments", models.ListAssignment.objects.select_related("list"))]
    )
    def lists(root: models.Book, info: strawberry.Info) -> list[List]:
        own = reader_of(info)
        mine = [a.list for a in root.list_assignments.all() if own is not None and a.list.user_id == own]
        return t.cast("list[List]", mine)

    @strawberry_django.field(
        prefetch_related=[
            Prefetch(
                "generated_recommendations",
                models.BookRecommendation.objects.select_related("recommended_book"),
            )
        ]
    )
    def recommendations(root: models.Book) -> list[Recommendation]:
        return t.cast(
            "list[Recommendation]",
            sorted(root.generated_recommendations.all(), key=lambda r: -r.similarity_score),
        )

    @strawberry_django.field(prefetch_related=["reviews"])
    def average_rating(root: models.Book, info: strawberry.Info) -> float | None:
        ratings = [r.rating for r in _reviews(root, info) if r.rating is not None]
        return sum(ratings) / len(ratings) if ratings else None

    @strawberry_django.field(prefetch_related=["reviews"])
    def latest_review_date(root: models.Book, info: strawberry.Info) -> dt.date | None:
        dates = [r.date_read for r in _reviews(root, info) if r.date_read]
        return max(dates) if dates else None

    @strawberry_django.field(prefetch_related=["reviews"])
    def is_read(root: models.Book, info: strawberry.Info) -> bool:
        return bool(_reviews(root, info))

    @strawberry_django.field(only=["purchase_date", "sale_date"])
    def is_owned(root: models.Book) -> bool:
        return root.is_owned()

    @strawberry_django.field(only=["sale_date"])
    def is_sold(root: models.Book) -> bool:
        return root.is_sold()

    @strawberry_django.field(only=["image_link", "isbn"])
    def image_url(root: models.Book) -> str:
        return root.image_link_failover
