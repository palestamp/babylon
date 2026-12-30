"""Query-count budgets for the hot paths, to catch N+1 regressions.

Each test does two things:

* grows the data (books with reviews, works, lists and covers) and asserts the
  query count does not change, so any per-row lazy load fails the test;
* asserts a ceiling (the budget, documented next to the test) so the constant
  part cannot creep up unnoticed.

When a budget fails after a legitimate change, raise the ceiling and say why.
"""

import io
import json
from collections.abc import Callable
from datetime import date
from unittest.mock import patch

import numpy as np
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.http.response import HttpResponseBase
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from library.models import ApiToken, Book, BookEmbedding, ImageData, Work
from library.services import lists
from library.services.semantic_search import clear_index_cache
from library.tests.factories import owner
from webapp.harness import QueryBudgetCase

from .factories import make_book, make_list, make_review


def _png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buf, "PNG")
    return buf.getvalue()


class QueryBudgetTestCase(QueryBudgetCase):
    """Fixture with `grow()` to add books carrying every related row type."""

    def setUp(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.list = make_list("Shelf")
        self.other_list = make_list("Other")
        self.n = 0
        self.grow(3)

    def grow(self, count: int) -> list[Book]:
        books = []
        for _ in range(count):
            self.n += 1
            book = make_book(
                f"Book {self.n}",
                isbn=str(self.n),
                purchase_date=date(2020, 1, self.n % 28 + 1),
                purchase_price=1000,
                number_of_pages=100,
            )
            make_review(book, date_read=date(2021, 1, 1), rating=4)
            make_review(book, date_read=date(2022, 1, 1), rating=5)
            Work.objects.create(book=book, title=f"Work {self.n}", position=0)
            ImageData.objects.create(book=book, original_image_blob=_png())
            books.append(book)
        ids = [b.pk for b in books]
        with patch("library.services.book_embedder.BookEmbedder"):
            lists.add_books(self.list, ids)
            lists.add_books(self.other_list, ids[::2])
        return books


class ViewQueryBudgets(QueryBudgetTestCase):
    def test_book_list(self) -> None:
        # session + user, count, books, list-assignment prefetch, filter chips / list menu
        self.assert_budget(lambda: self.client.get(reverse("library:book_list")), 9)

    def test_book_list_htmx(self) -> None:
        # the fragment skips the page chrome, so it is never more than the full page
        self.assert_budget(lambda: self.client.get(reverse("library:book_list"), HTTP_HX_REQUEST="true"), 8)

    def test_book_list_search(self) -> None:
        # with words to match: their ranks, and the snippets of the page's books
        url = reverse("library:book_list")
        assert self.client.get(url, {"search": "#own book"}).context["total_count"]
        self.assert_budget(lambda: self.client.get(url, {"search": "#own book"}), 11)

    def test_book_list_search_fragment(self) -> None:
        url = reverse("library:book_list")
        # the filters come along with the first page: 3 queries
        self.assert_budget(lambda: self.client.get(url, {"search": "#own book"}, HTTP_HX_REQUEST="true"), 10)

    def test_book_detail(self) -> None:
        book = Book.objects.first()
        assert book is not None
        # constant for this book however many other books exist
        self.assert_budget(lambda: self.client.get(reverse("library:book_detail", args=(book.pk,))), 8)

    def test_add_books_to_a_list(self) -> None:
        # however many books are chosen, their chips take two queries: the books and their lists
        shelf = lists.create_list(owner(), "Added to")
        url = reverse("library:list_add_books")

        def add() -> HttpResponseBase:
            shelf.assignments.all().delete()
            return self.client.post(
                url, {"book_ids": list(Book.objects.values_list("pk", flat=True)), "list_id": shelf.pk}
            )

        self.assert_budget(add, 18)

    def test_book_suggestions(self) -> None:
        # session + user, the reader's permissions, the books, reviews, shelves and works, then the matched books
        url = reverse("library:book_suggestions")
        self.assert_budget(lambda: self.client.get(url, {"search": "Book 1"}), 9)

    def test_list_index(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("library:list_index")), 4)

    def test_list_detail(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("library:list_detail", args=(self.list.pk,))), 5)

    def test_cost_graph(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("library:library_cost_graph")), 10)


class TenantViewQueryBudgets(QueryBudgetTestCase):
    """The same pages for a tenant with her own reviews: the owner's budgets plus the two permission queries
    (her user and group permissions, read once a request)."""

    def setUp(self) -> None:
        from django.contrib.auth.models import Group, User

        from library.access import TENANT_GROUP

        self.tenant = User.objects.create_user("tenant", password="p")
        self.tenant.groups.add(Group.objects.get(name=TENANT_GROUP))
        super().setUp()
        self.client.force_login(self.tenant)

    def grow(self, count: int) -> list[Book]:
        books = super().grow(count)
        for book in books:
            make_review(book, date_read=date(2023, 1, 1), rating=3, user=self.tenant)
        return books

    def test_book_list(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("library:book_list")), 11)

    def test_book_detail(self) -> None:
        book = Book.objects.first()
        assert book is not None
        self.assert_budget(lambda: self.client.get(reverse("library:book_detail", args=(book.pk,))), 10)

    def test_cost_graph(self) -> None:
        # only the reading section (no lifecycles): 9, plus the permissions
        self.assert_budget(lambda: self.client.get(reverse("library:library_cost_graph")), 11)


class SemanticSearchQueryBudgets(QueryBudgetTestCase):
    def test_about_search(self) -> None:
        # the book list (9) plus the embedding cache key; the vectors are only read again when an embedding changes
        for book in Book.objects.all():
            embedding = BookEmbedding(book=book, model_version=settings.AI_EMBEDDING_MODEL)
            embedding.set_vector([1.0, 0.0])
            embedding.save()
        vector = np.array([1.0, 0.0], dtype=np.float32)
        with (
            patch("library.services.semantic_search.query_vector", return_value=vector),
            override_settings(OPENAI_API_KEY="test-key"),
        ):
            clear_index_cache()
            search = {"search": '#about:"sea" #own'}
            self.client.get(reverse("library:book_list"), search)  # loads the index: only changes bring that cost back
            self.assert_budget(lambda: self.client.get(reverse("library:book_list"), search), 10)


class GraphQLQueryBudgets(QueryBudgetTestCase):
    QUERY = """{ books(limit: 100) {
        title isOwned isSold averageRating
        reviews { rating dateRead } works { title } lists { slug }
    } }"""

    def test_books_with_nested_fields(self) -> None:
        def post():
            return self.client.post(
                reverse("library:graphql"),
                json.dumps({"query": self.QUERY}),
                content_type="application/json",
            )

        # session + user, then one query each for books, reviews, works and lists
        self.assert_budget(post, 6)
        self.assertNotIn("errors", post().json())


class GraphQLListQueryBudgets(QueryBudgetTestCase):
    QUERY = """{ lists { name books {
        title isRead isOwned averageRating works { title read } lists { slug } recommendations { similarityScore }
    } } }"""

    def ask(self) -> HttpResponseBase:
        response = self.client.post(
            reverse("library:graphql"), json.dumps({"query": self.QUERY}), content_type="application/json"
        )
        self.assertNotIn("errors", response.json())
        return response

    # session + user, lists, their assignments and books, then one each for reviews, works, work reads, the books'
    # lists and recommendations
    BUDGET = 10

    def test_more_books_in_the_lists(self) -> None:
        self.assert_budget(self.ask, self.BUDGET)

    def test_more_lists(self) -> None:
        def count() -> int:
            with CaptureQueriesContext(connection) as ctx:
                self.ask()
            return len(ctx)

        books = list(Book.objects.all())
        before = count()
        for n in range(6):
            make_list(f"More {n}", books)
        make_list("Empty")
        self.assertEqual(count(), before)


class McpQueryBudgets(QueryBudgetTestCase):
    def setUp(self) -> None:
        super().setUp()
        _, self.key = ApiToken.issue(get_user_model().objects.get(username="u"))

    def tool(self, name: str, **arguments: object) -> Callable[[], HttpResponseBase]:
        def post() -> HttpResponseBase:
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
            response = self.client.post(
                "/library/mcp",
                json.dumps(body),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Token {self.key}",
            )
            self.assertFalse(response.json()["result"]["isError"], response.json())
            return response

        return post

    # token + user, then one query each for books, review summaries, shelves and works
    def test_library_snapshot(self) -> None:
        self.assert_budget(self.tool("library_snapshot"), 6)

    def test_find(self) -> None:
        self.assert_budget(self.tool("find", query="Book 2"), 6)

    def test_check_many(self) -> None:
        items = [{"author": "Author", "title": f"Book {n}"} for n in range(1, 51)]
        self.assert_budget(self.tool("check_many", items=items), 6)

    def test_reading_history(self) -> None:
        # plus the reviews themselves
        self.assert_budget(self.tool("reading_history"), 7)


class ServiceQueryBudgets(TestCase):
    def test_add_books(self) -> None:
        def run(count: int) -> int:
            list_ = make_list(f"L{count}")
            ids = [make_book(f"B{count}-{i}").pk for i in range(count)]
            with CaptureQueriesContext(connection) as ctx:
                lists.add_books(list_, ids)
            return len(ctx)

        small, big = run(2), run(12)
        self.assertEqual(small, big)
        self.assertLessEqual(big, 5)
