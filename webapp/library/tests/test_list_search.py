from datetime import date
from django.contrib.auth import get_user_model
from django.test import Client
from django.test import TestCase
from django.urls import reverse
from library.services.book_search import BookSearch


class ListsInSearchAndRenderingMixin:
    client: Client

    def setUp(self):
        from django.contrib.auth import get_user_model
        from library.models import Book, Review
        from library.services import lists
        import datetime

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))

        def make(title, description=""):
            book = Book(title=title, author="Author", description=description)
            book.save(image_link_changed=False, generate_embedding=False)
            return book

        self.make = make
        self.horror_read = make("Alpha")
        self.horror_unread = make("Beta")
        self.scifi = make("Gamma")
        self.none = make("Delta")
        Review.objects.create(book=self.horror_read, date_read=datetime.date(2024, 1, 1), rating=5)

        self.horror = lists.create_list("Weird Horror")
        self.sci_fi = lists.create_list("Sci Fi")
        lists.add_books(self.horror, [self.horror_read.pk, self.horror_unread.pk])
        lists.add_books(self.sci_fi, [self.scifi.pk])


class TestListSearch(ListsInSearchAndRenderingMixin, TestCase):
    def _titles(self, query):
        from library.models import Book

        return sorted(Book.objects.search(query).values_list("title", flat=True))

    def test_at_slug_matches_list_members(self):
        self.assertEqual(self._titles("@weird-horror"), ["Alpha", "Beta"])

    def test_at_slug_is_exact_not_prefix(self):
        self.assertEqual(self._titles("@weird"), [])

    def test_at_slug_is_case_insensitive(self):
        self.assertEqual(self._titles("@Weird-Horror"), ["Alpha", "Beta"])

    def test_unknown_slug_matches_nothing(self):
        self.assertEqual(self._titles("@nope"), [])

    def test_and_of_lists_matches_books_in_both(self):
        from library.services import lists

        lists.add_books(self.sci_fi, [self.horror_read.pk])
        self.assertEqual(self._titles("@weird-horror & @sci-fi"), ["Alpha"])
        self.assertEqual(self._titles("@weird-horror @sci-fi"), ["Alpha"])  # implicit AND

    def test_and_of_lists_with_no_overlap_is_empty(self):
        self.assertEqual(self._titles("@weird-horror & @sci-fi"), [])

    def test_in_one_list_but_not_another(self):
        from library.services import lists

        lists.add_books(self.sci_fi, [self.horror_read.pk])
        self.assertEqual(self._titles("@weird-horror & ~@sci-fi"), ["Beta"])

    def test_three_lists_anded(self):
        from library.services import lists

        third = lists.create_list("Third")
        lists.add_books(self.sci_fi, [self.horror_read.pk, self.horror_unread.pk])
        lists.add_books(third, [self.horror_read.pk])
        self.assertEqual(self._titles("@weird-horror & @sci-fi & @third"), ["Alpha"])

    def test_plain_terms_may_match_different_lists_of_the_same_book(self):
        from library.services import lists

        lists.add_books(self.sci_fi, [self.horror_read.pk])
        self.assertEqual(self._titles("horror sci"), ["Alpha"])

    def test_negated_list(self):
        self.assertEqual(self._titles("~@weird-horror"), ["Delta", "Gamma"])

    def test_or_of_lists(self):
        self.assertEqual(self._titles("@weird-horror | @sci-fi"), ["Alpha", "Beta", "Gamma"])

    def test_list_combined_with_filter(self):
        self.assertEqual(self._titles("@weird-horror & #read"), ["Alpha"])

    def test_book_in_two_matching_lists_appears_once(self):
        from library.services import lists

        lists.add_books(self.sci_fi, [self.horror_read.pk])
        self.assertEqual(self._titles("@weird-horror | @sci-fi").count("Alpha"), 1)

    def test_plain_term_matches_list_name(self):
        self.assertEqual(self._titles("horror"), ["Alpha", "Beta"])

    def test_search_help_documents_list_syntax(self):
        from library.services.book_search import BookSearch

        self.assertIn("@list-name", BookSearch.__doc__ or "")


class TestListChips(ListsInSearchAndRenderingMixin, TestCase):
    def test_grid_shows_chips_linking_to_search(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_list"))
        self.assertContains(response, 'href="/library/?search=%40weird-horror">@weird-horror</a>', count=2)
        self.assertContains(response, ">@sci-fi</a>", count=1)

    def test_chip_href_actually_filters_the_grid(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_list"), {"search": "@sci-fi"})
        self.assertContains(response, "Gamma")
        self.assertNotContains(response, "Alpha")

    def test_detail_shows_lists_as_pills_not_description_chips(self):
        from django.urls import reverse

        self.horror_read.description = "A story."
        self.horror_read.save(image_link_changed=False, generate_embedding=False)
        response = self.client.get(reverse("library:book_detail", args=(self.horror_read.pk,)))
        self.assertContains(response, "A story.")
        self.assertContains(response, "list-pill")
        self.assertNotContains(response, "list-chips")

    def test_book_without_lists_has_no_chip_paragraph(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_detail", args=(self.none.pk,)))
        self.assertNotContains(response, "list-chips")

    def test_stray_hash_word_in_description_is_not_a_heading_or_link(self):
        from django.urls import reverse

        self.none.description = "Read this #fiction book"
        self.none.save(image_link_changed=False, generate_embedding=False)
        response = self.client.get(reverse("library:book_detail", args=(self.none.pk,)))
        self.assertContains(response, "Read this #fiction book")
        self.assertNotContains(response, "<h1>")

    def test_grid_list_queries_do_not_grow_with_books(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from django.urls import reverse
        from library.services import lists

        def list_queries():
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(reverse("library:book_list"))
            # other per-book queries (ratings, thumbnails) pre-date lists
            return len([q for q in ctx.captured_queries if "library_listassignment" in q["sql"]])

        before = list_queries()
        for i in range(6):
            book = self.make(f"Extra {i}")
            lists.add_books(self.horror, [book.pk])
            lists.add_books(self.sci_fi, [book.pk])
        self.assertEqual(list_queries(), before)
