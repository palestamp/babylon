import datetime as dt
import typing as t

import strawberry_django
from django.db.models import Prefetch

from .. import models

# Resolvers receive the Django model instance as `root` and return model
# instances for fields declared as the strawberry types below; `t.cast` bridges
# the two (strawberry_django maps them at runtime).


@strawberry_django.type(models.Review, fields=["id", "date_read", "rating", "review", "created_at", "updated_at"])
class Review:
    book: "Book"


@strawberry_django.type(models.Work, fields=["id", "title", "read", "number_of_pages", "date_read"])
class Work:
    book: "Book"


@strawberry_django.type(models.List, fields=["id", "name", "slug", "created_at"])
class List:
    @strawberry_django.field(
        prefetch_related=[Prefetch("assignments", models.ListAssignment.objects.select_related("book"))]
    )
    def books(root: models.List) -> list["Book"]:
        # `assignments` is rank-ordered, so list order is preserved.
        return t.cast("list[Book]", [a.book for a in root.ordered_assignments()])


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
    reviews: list[Review]
    works: list[Work]

    @strawberry_django.field(
        prefetch_related=[Prefetch("list_assignments", models.ListAssignment.objects.select_related("list"))]
    )
    def lists(root: models.Book) -> list[List]:
        return t.cast("list[List]", [a.list for a in root.list_assignments.all()])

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
    def average_rating(root: models.Book) -> float | None:
        ratings = [r.rating for r in root.reviews.all() if r.rating is not None]
        return sum(ratings) / len(ratings) if ratings else None

    @strawberry_django.field(prefetch_related=["reviews"])
    def latest_review_date(root: models.Book) -> dt.date | None:
        dates = [r.date_read for r in root.reviews.all() if r.date_read]
        return max(dates) if dates else None

    @strawberry_django.field(prefetch_related=["reviews"])
    def is_read(root: models.Book) -> bool:
        return len(root.reviews.all()) > 0

    @strawberry_django.field(only=["purchase_date", "sale_date"])
    def is_owned(root: models.Book) -> bool:
        return root.is_owned()

    @strawberry_django.field(only=["sale_date"])
    def is_sold(root: models.Book) -> bool:
        return root.is_sold()

    @strawberry_django.field(only=["image_link", "isbn"])
    def image_url(root: models.Book) -> str:
        return root.image_link_failover
