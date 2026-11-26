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
from datetime import date, time
from unittest.mock import patch

import numpy as np
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.http.response import HttpResponseBase
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from library.models import ApiToken, Book, BookEmbedding, ImageData, Work
from library.services import lists
from library.services.semantic_search import clear_index_cache
from planner.models import Series, Skip, Step
from planner.services.scheduler import replan

from .factories import make_book, make_list, make_review


def _png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(buf, "PNG")
    return buf.getvalue()


class QueryBudgetTestCase(TestCase):
    """Fixture with `grow()` to add books carrying every related row type."""

    def setUp(self) -> None:
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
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

    def count(self, call: Callable[[], HttpResponseBase]) -> int:
        with CaptureQueriesContext(connection) as ctx:
            response = call()
        self.assertEqual(response.status_code, 200)
        return len(ctx)

    def assert_budget(self, call: Callable[[], HttpResponseBase], budget: int) -> None:
        """`call()` must run in at most `budget` queries, whatever the row count."""
        before = self.count(call)
        self.grow(6)
        after = self.count(call)
        self.assertEqual(before, after, "query count grows with the number of books (N+1)")
        self.assertLessEqual(after, budget, f"{after} queries, budget {budget}")


class ViewQueryBudgets(QueryBudgetTestCase):
    def test_book_list(self) -> None:
        # session + user, count, books, list-assignment prefetch, filter chips / list menu
        self.assert_budget(lambda: self.client.get(reverse("library:book_list")), 9)

    def test_book_list_htmx(self) -> None:
        # the fragment skips the page chrome, so it is never more than the full page
        self.assert_budget(lambda: self.client.get(reverse("library:book_list"), HTTP_HX_REQUEST="true"), 8)

    def test_book_list_search(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("library:book_list"), {"q": "#own book"}), 9)

    def test_book_detail(self) -> None:
        book = Book.objects.first()
        assert book is not None
        # constant for this book however many other books exist
        self.assert_budget(lambda: self.client.get(reverse("library:book_detail", args=(book.pk,))), 8)

    def test_list_index(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("library:list_index")), 4)

    def test_list_detail(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("library:list_detail", args=(self.list.pk,))), 5)

    def test_cost_graph(self) -> None:
        self.assert_budget(lambda: self.client.get(reverse("library:library_cost_graph")), 10)


class PlannerQueryBudgets(QueryBudgetTestCase):
    settled = True  # re-plan after growing, like the writes in the app do; a page then only reads

    def grow(self, count: int) -> list[Book]:
        """A recurring stream and a chain of steps per round."""
        for _ in range(count):
            self.n += 1
            Series.objects.create(
                title=f"Stream {self.n}",
                kind=Series.Kind.RECURRING,
                priority=self.n,
                start=timezone.now(),
                duration_minutes=30,
                rrule="FREQ=DAILY",
                color="#336699",
            )
            chain = Series.objects.create(title=f"Chain {self.n}", kind=Series.Kind.CHAIN, window_start=time(18))
            previous = Series.objects.filter(kind=Series.Kind.CHAIN).exclude(pk=chain.pk).order_by("-pk").first()
            if previous is not None:
                chain.depends_on.add(previous)
            Step.objects.bulk_create(
                Step(
                    series=chain,
                    position=i,
                    title=f"Step {i}",
                    duration_minutes=45,
                    splittable=i == 2,
                    deadline=timezone.now(),
                )
                for i in range(1, 4)
            )
            Skip.objects.create(series=Series.objects.get(title=f"Stream {self.n}"), original_start=timezone.now())
        if self.settled:
            replan()
        return []

    def test_agenda(self) -> None:
        self.grow(1)
        # the session and the user, then the series, steps, skips, step parts and chain dependencies
        self.assert_budget(lambda: self.client.get(reverse("planner:agenda")), 8)

    def test_a_stale_plan_is_brought_up_to_date_in_a_constant_number_of_queries(self) -> None:
        self.settled = False  # steps added without a re-plan: the page has to sync the stored plan
        self.grow(1)
        # the usual loads, then the diff, the part and step writes, and the plan read again. Only the ceiling is
        # asserted: which writes happen (update, create, delete) depends on how the clock moved the plan.
        self.count(lambda: self.client.get(reverse("planner:agenda")))
        self.grow(6)
        queries = self.count(lambda: self.client.get(reverse("planner:agenda")))
        self.assertLessEqual(queries, 23)

    def test_week(self) -> None:
        self.grow(1)
        # the same loads as the agenda: the grid is laid out in memory
        self.assert_budget(lambda: self.client.get(reverse("planner:week")), 8)

    def test_series_detail(self) -> None:
        self.grow(1)
        chain = Series.objects.get(title="Chain 1")
        # the same loads: the page picks its series from them
        self.assert_budget(lambda: self.client.get(reverse("planner:series_detail", args=(chain.pk,))), 8)

    def test_replan(self) -> None:
        def run(rounds: int) -> int:
            self.grow(rounds)
            with CaptureQueriesContext(connection) as ctx:
                replan()
            return len(ctx)

        small, big = run(1), run(6)
        self.assertEqual(small, big)
        # the savepoint, the five loads, the new parts, the steps' summary and the release; moved or removed
        # parts add one update and one delete, never one per row
        self.assertLessEqual(big, 11)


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
            with CaptureQueriesContext(connection) as ctx, patch.object(lists, "refresh_embeddings"):
                lists.add_books(list_, ids)
            return len(ctx)

        small, big = run(2), run(12)
        self.assertEqual(small, big)
        self.assertLessEqual(big, 5)
