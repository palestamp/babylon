import datetime as dt
import typing as t

import strawberry_django
from django.db.models import Prefetch

from .. import models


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
    def books(self) -> list["Book"]:
        # `assignments` is rank-ordered, so list order is preserved.
        return [a.book for a in self.ordered_assignments()]  # type: ignore[attr-defined]


@strawberry_django.type(
    models.BookRecommendation,
    fields=["id", "similarity_score", "recommendation_type", "created_at"],
)
class Recommendation:
    recommended_book: "Book"


@strawberry_django.type(
    models.Book,
    fields=[
        "id", "isbn", "title", "description", "author", "publisher",
        "publish_year", "first_publish_year", "language_code", "number_of_pages",
        "goodreads_id", "image_link", "purchase_date", "purchase_price",
        "sale_date", "sale_price", "updated_at",
    ],
)
class Book:
    reviews: list[Review]
    works: list[Work]

    @strawberry_django.field(
        prefetch_related=[Prefetch("list_assignments", models.ListAssignment.objects.select_related("list"))]
    )
    def lists(self) -> list[List]:
        return [a.list for a in self.list_assignments.all()]  # type: ignore[attr-defined]

    @strawberry_django.field(
        prefetch_related=[
            Prefetch(
                "generated_recommendations",
                models.BookRecommendation.objects.select_related("recommended_book"),
            )
        ]
    )
    def recommendations(self) -> list[Recommendation]:
        return sorted(
            self.generated_recommendations.all(),  # type: ignore[attr-defined]
            key=lambda r: -r.similarity_score,  # type: ignore[attr-defined]
        )

    @strawberry_django.field(prefetch_related=["reviews"])
    def average_rating(self) -> t.Optional[float]:
        ratings = [r.rating for r in self.reviews.all() if r.rating is not None]  # type: ignore[attr-defined]
        return sum(ratings) / len(ratings) if ratings else None

    @strawberry_django.field(prefetch_related=["reviews"])
    def latest_review_date(self) -> t.Optional[dt.date]:
        dates = [r.date_read for r in self.reviews.all() if r.date_read]  # type: ignore[attr-defined]
        return max(dates) if dates else None

    @strawberry_django.field(prefetch_related=["reviews"])
    def is_read(self) -> bool:
        return len(self.reviews.all()) > 0  # type: ignore[attr-defined]

    @strawberry_django.field(only=["purchase_date", "sale_date"])
    def is_owned(self) -> bool:
        return self.is_owned()  # type: ignore[attr-defined,operator]

    @strawberry_django.field(only=["sale_date"])
    def is_sold(self) -> bool:
        return self.is_sold()  # type: ignore[attr-defined,operator]

    @strawberry_django.field(only=["image_link", "isbn"])
    def image_url(self) -> str:
        return self.image_link_failover  # type: ignore[attr-defined]
