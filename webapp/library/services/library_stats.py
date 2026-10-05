from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Count, Exists, OuterRef, Sum
from django.db.models.functions import ExtractYear

from ..models import Book, Review


@dataclass
class LibrarySummary:
    total_cost: float
    size: int
    read_count: int
    read_percent_books: float
    total_pages: int
    read_pages: int
    read_percent_pages: float


def get_yearly_reading_stats() -> list[dict]:
    """Books and pages read per year, counted from reviews of owned books.

    Every review contributes one "read" in the year of its date_read, so a
    book read more than once counts (and contributes its pages) each time.
    """
    rows = (
        Review.objects.filter(book__purchase_date__isnull=False)
        .annotate(year=ExtractYear("date_read"))
        .values("year")
        .annotate(books=Count("id"), pages=Sum("book__number_of_pages"))
        .order_by("year")
    )
    return [
        {
            "year": row["year"],
            "books": row["books"],
            "pages": row["pages"] or 0,
        }
        for row in rows
    ]


def get_library_summary() -> LibrarySummary:
    """Current-state numbers for the owned part of the library."""
    owned_books = Book.objects.filter(purchase_date__isnull=False)

    totals = owned_books.aggregate(
        total_cost=Sum("purchase_price"),
        size=Count("id"),
        total_pages=Sum("number_of_pages"),
    )
    size = totals["size"] or 0
    total_cost = (totals["total_cost"] or 0) / 100.0
    total_pages = totals["total_pages"] or 0

    read_books = owned_books.annotate(
        has_review=Exists(Review.objects.filter(book_id=OuterRef("pk")))
    ).filter(has_review=True)

    read_totals = read_books.aggregate(
        read_count=Count("id"),
        read_pages=Sum("number_of_pages"),
    )
    read_count = read_totals["read_count"] or 0
    read_pages = read_totals["read_pages"] or 0

    read_percent_books = (read_count / size * 100) if size else 0.0
    read_percent_pages = (read_pages / total_pages * 100) if total_pages else 0.0

    return LibrarySummary(
        total_cost=total_cost,
        size=size,
        read_count=read_count,
        read_percent_books=read_percent_books,
        total_pages=total_pages,
        read_pages=read_pages,
        read_percent_pages=read_percent_pages,
    )
