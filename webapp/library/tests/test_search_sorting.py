from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

from django.test import TestCase
from django.urls import reverse

from library.models import Book
from library.services.book_listing import add_snippets
from library.services.book_search import BookSearch, QueryParser, more_filters, parse

from .factories import make_book, make_list, make_review, owner
from .test_task_progress import person


def shape(node: Any) -> Any:
    if node is None:
        return None
    return tuple(
        shape(value) if hasattr(value, "__slots__") else value
        for value in (getattr(node, name) for name in node.__slots__)
    )


class SortingTests(TestCase):
    def setUp(self) -> None:
        for title in ("Harbour", "Harbour", "Winter harbour"):
            make_review(make_book(title=title), date_read=date(2024, 1, 1), rating=4)

    def test_every_sort_and_direction_works_with_and_without_words(self) -> None:
        self.client.force_login(person("u"))
        for sort in BookSearch.SORT_FIELD_MAP:
            for direction in ("", " #asc", " #desc"):
                for words in ("", "harbour "):
                    query = f"{words}{sort}{direction}"
                    with self.subTest(query=query):
                        response = self.client.get(reverse("library:book_list"), {"search": query})

                        self.assertEqual(response.status_code, 200)
                        list(Book.objects.search(query, owner().pk))

    def test_equal_books_are_ordered_by_pk(self) -> None:
        for query in ("harbour", "#by:title", "#by:title #desc", "#by:year", "#by:rating #desc"):
            with self.subTest(query=query):
                twins = [book.pk for book in Book.objects.search(query, owner().pk) if book.title == "Harbour"]
                self.assertEqual(twins, sorted(twins))


class RankLookupTests(TestCase):
    def test_ranks_and_snippets_reach_books_in_every_bucket(self) -> None:
        best = make_book(pk=5, title="Harbour harbour", description="The harbour.")
        other = make_book(pk=BookSearch.LOOKUP_BUCKET * 3 + 1, title="Town", description="Near a harbour.")

        found = list(Book.objects.search("harbour", owner().pk))
        add_snippets(found, "harbour")

        self.assertEqual(found, [best, other])
        self.assertTrue(all(book.search_rank is not None for book in found))
        self.assertIn("\x02harbour\x03", found[1].search_snippet)


class ParsingTests(TestCase):
    def test_searches_at_once_parse_as_each_would_alone(self) -> None:
        queries = [f'word{n} (other | ~third) #author:"A B" tail{n}' for n in range(200)]
        alone = [shape(QueryParser().parse_expression(query)) for query in queries]

        parse.cache_clear()
        with ThreadPoolExecutor(8) as threads:
            together = [shape(tree) for tree in threads.map(parse, queries)]

        self.assertEqual(together, alone)


class NoListsTests(TestCase):
    def test_a_book_in_any_list_of_mine_has_one(self) -> None:
        loose, shelved, hers = make_book(title="Loose"), make_book(title="Shelved"), make_book(title="Hers")
        make_list("Mine alone", [shelved])
        other = person("other")
        make_list("Her shelf", [hers], user=other)

        found = set(Book.objects.search("#missing:lists", owner().pk))

        self.assertEqual(found, {loose, hers})
        self.assertEqual(set(Book.objects.search("#missing:lists", other.pk)), {loose, shelved})
        self.assertEqual(list(Book.objects.search("#missing:lists", None)), [])
        self.assertNotIn("no lists", str(more_filters(None)))
