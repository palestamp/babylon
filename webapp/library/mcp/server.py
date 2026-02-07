"""
MCP (Model Context Protocol) server for the Babylon Library app.

This server provides read-only access to the library data for LLM agents.
It exposes tools for querying books, reviews, works, and statistics.
"""
from __future__ import annotations
import sys
import logging
import json

from rest_framework import serializers
from library.models import Book, Review, Work
from asgiref.sync import sync_to_async
from mcp.server.fastmcp import FastMCP

# Configure logging to stderr (stdout is reserved for MCP protocol)
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s %(name)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger(__name__)

# Initialize FastMCP server
mcp = FastMCP("Babylon Library", mount_path="/mcp", debug=True)


def _serialize_book(book, include_related: bool = True):
    """Serialize a Book model instance using existing serializer."""
    serializer = BookSerializer(book)
    return serializer.data


def _serialize_books(books):
    """Serialize multiple books."""
    serializer = BookSerializer(books, many=True)
    return serializer.data


# ============ SYNC DB FUNCTIONS ============
# These are wrapped with sync_to_async in the tool functions


def _list_books_sync(search: str, page: int, page_size: int) -> str:
    from library.models import Book

    page_size = min(max(1, page_size), 100)
    page = max(1, page)

    queryset = Book.objects.search(search).prefetch_related("reviews", "works")
    total = queryset.count()

    start = (page - 1) * page_size
    end = start + page_size
    books = list(queryset[start:end])

    return json.dumps(
        {
            "books": _serialize_books(books),
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            },
        },
        default=str,
    )


def _get_book_sync(book_id: int | None, isbn: str | None) -> str:
    from library.models import Book

    if book_id is None and isbn is None:
        return json.dumps({"error": "Either book_id or isbn must be provided"})

    try:
        if book_id:
            book = Book.objects.prefetch_related("reviews", "works").get(id=book_id)
        else:
            book = Book.objects.prefetch_related("reviews", "works").get(isbn=isbn)
        return json.dumps(_serialize_book(book), default=str)
    except Book.DoesNotExist:
        return json.dumps({"error": "Book not found"})


def _get_book_reviews_sync(book_id: int) -> str:
    from library.models import Review

    reviews = Review.objects.filter(book_id=book_id).order_by("-date_read")
    serializer = ReviewSerializer(reviews, many=True)
    return json.dumps(serializer.data, default=str)


def _get_book_works_sync(book_id: int) -> str:
    from library.models import Work

    works = Work.objects.filter(book_id=book_id).order_by("id")
    serializer = WorkSerializer(works, many=True)
    return json.dumps(serializer.data, default=str)


def _get_library_statistics_sync() -> str:
    from django.db.models import Avg, Sum, Count
    from library.models import Book, Review

    books = Book.objects.all()

    # Books by language
    books_by_language = dict(
        books.exclude(language_code__isnull=True)
        .exclude(language_code="")
        .values_list("language_code")
        .annotate(count=Count("id"))
    )

    stats = {
        "total_books": books.count(),
        "books_read": books.filter(reviews__isnull=False).distinct().count(),
        "books_owned": books.filter(purchase_date__isnull=False).count(),
        "total_pages": books.aggregate(Sum("number_of_pages"))["number_of_pages__sum"]
        or 0,
        "average_rating": Review.objects.filter(rating__isnull=False).aggregate(
            Avg("rating")
        )["rating__avg"],
        "total_spent_cents": books.aggregate(Sum("purchase_price"))[
            "purchase_price__sum"
        ]
        or 0,
        "books_by_language": books_by_language,
    }

    return json.dumps(stats, default=str)


def _get_book_recommendations_sync(book_id: int, limit: int) -> str:
    from library.models import Book
    from library.services.semantic_recommender import SemanticRecommender

    try:
        book = Book.objects.get(id=book_id)
    except Book.DoesNotExist:
        return json.dumps({"error": "Book not found"})

    recommender = SemanticRecommender(max_recommendations=limit)
    recommendations = recommender.get_recommendations(book)

    result = []
    for rec in recommendations:
        result.append(
            {
                "book": _serialize_book(rec.recommended_book, include_related=False),
                "similarity_score": rec.similarity_score,
                "recommendation_type": rec.recommendation_type,
            }
        )

    return json.dumps(result, default=str)


def _books_resource_sync() -> str:
    from library.models import Book
    books = Book.objects.prefetch_related("reviews", "works").all()[:100]
    return json.dumps(_serialize_books(books), default=str)


def _book_resource_sync(book_id: str) -> str:
    from library.models import Book
    try:
        book = Book.objects.prefetch_related("reviews", "works").get(id=int(book_id))
        return json.dumps(_serialize_book(book), default=str)
    except (Book.DoesNotExist, ValueError):
        return json.dumps({"error": "Book not found"})


def _book_reviews_resource_sync(book_id: str) -> str:
    from library.models import Review
    reviews = Review.objects.filter(book_id=int(book_id))
    return json.dumps(ReviewSerializer(reviews, many=True).data, default=str)


def _book_works_resource_sync(book_id: str) -> str:
    from library.models import Work
    works = Work.objects.filter(book_id=int(book_id))
    return json.dumps(WorkSerializer(works, many=True).data, default=str)


# ============ ASYNC TOOLS ============


@mcp.tool()
async def list_books(
    search: str = "",
    page: int = 1,
    page_size: int = 20,
) -> str:
    """
    List books from the library with optional filtering and pagination.

    Args:
        search: Search query supporting advanced syntax:
            - Simple text: "python django" (AND search)
            - OR search: "python | javascript"
            - Filters: #read, #own, #5s, #4s, #3s, #2s, #1s, #en, #ru, #works
            - Author: #author:"Terry Pratchett"
            - Sorting: #by:rating, #by:read, #by:bought, #by:title, #by:year, #by:pages
            - Direction: #asc, #desc
            - Negation: ~#read (unread books)
            - Grouping: (#en | #ru) & #own
        page: Page number (1-indexed), default 1
        page_size: Number of books per page (max 100), default 20

    Returns:
        JSON with books array and pagination info
    """
    return await sync_to_async(_list_books_sync, thread_sensitive=True)(
        search, page, page_size
    )


@mcp.tool()
async def get_book(book_id: int | None = None, isbn: str | None = None) -> str:
    """
    Get detailed information about a specific book by ID or ISBN.

    Args:
        book_id: The database ID of the book
        isbn: The ISBN of the book (10 or 13 digit)

    Returns:
        JSON with full book details including reviews, works, and computed fields
    """
    return await sync_to_async(_get_book_sync, thread_sensitive=True)(book_id, isbn)


@mcp.tool()
async def get_book_reviews(book_id: int) -> str:
    """
    Get all reviews for a specific book.

    Args:
        book_id: The database ID of the book

    Returns:
        JSON array of reviews with date_read, rating, and review text
    """
    return await sync_to_async(_get_book_reviews_sync, thread_sensitive=True)(book_id)


@mcp.tool()
async def get_book_works(book_id: int) -> str:
    """
    Get all works (individual stories, chapters, etc.) within a book.
    Useful for anthologies and short story collections.

    Args:
        book_id: The database ID of the book

    Returns:
        JSON array of works with id, title, and read status
    """
    return await sync_to_async(_get_book_works_sync, thread_sensitive=True)(book_id)


@mcp.tool()
async def get_library_statistics() -> str:
    """
    Get aggregate statistics about the library.

    Returns:
        JSON with:
        - total_books: Total number of books
        - books_read: Number of books that have been read
        - books_owned: Number of owned/purchased books
        - total_pages: Total pages across all books
        - average_rating: Average rating across all rated books
        - total_spent_cents: Total purchase amount in cents
        - books_by_language: Count by language code
    """
    return await sync_to_async(_get_library_statistics_sync, thread_sensitive=True)()


@mcp.tool()
async def get_book_recommendations(book_id: int, limit: int = 6) -> str:
    """
    Get AI-generated book recommendations similar to a given book.
    Uses semantic similarity based on book embeddings.

    Args:
        book_id: The database ID of the source book
        limit: Maximum number of recommendations (default: 6)

    Returns:
        JSON array of recommended books with similarity scores
    """
    return await sync_to_async(_get_book_recommendations_sync, thread_sensitive=True)(
        book_id, limit
    )


# ============ ASYNC RESOURCES ============


@mcp.resource("library://books")
async def books_resource() -> str:
    """List all books in the library (limited to first 100)."""
    return await sync_to_async(_books_resource_sync, thread_sensitive=True)()


@mcp.resource("library://books/{book_id}")
async def book_resource(book_id: str) -> str:
    """Get a specific book by ID."""
    return await sync_to_async(_book_resource_sync, thread_sensitive=True)(book_id)


@mcp.resource("library://books/{book_id}/reviews")
async def book_reviews_resource(book_id: str) -> str:
    """Get reviews for a specific book."""
    return await sync_to_async(_book_reviews_resource_sync, thread_sensitive=True)(
        book_id
    )


@mcp.resource("library://books/{book_id}/works")
async def book_works_resource(book_id: str) -> str:
    """Get works within a specific book."""
    return await sync_to_async(_book_works_resource_sync, thread_sensitive=True)(
        book_id
    )


@mcp.resource("library://statistics")
async def statistics_resource() -> str:
    """Get library statistics."""
    return await sync_to_async(_get_library_statistics_sync, thread_sensitive=True)()


class ReviewSerializer(serializers.ModelSerializer):
    class Meta:
        model = Review
        fields = ['id', 'date_read', 'rating', 'review', 'created_at', 'updated_at']


class WorkSerializer(serializers.ModelSerializer):
    class Meta:
        model = Work
        fields = ['id', 'title', 'read']


class BookSerializer(serializers.ModelSerializer):
    reviews = ReviewSerializer(many=True, read_only=True)
    works = WorkSerializer(many=True, read_only=True)

    class Meta:
        model = Book
        fields = [
            'id', 'isbn', 'title', 'author', 
            'first_publish_year', 'language_code', 'number_of_pages', 
            'reviews', 'works',
        ]