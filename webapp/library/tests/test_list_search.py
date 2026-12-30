from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from library.services.book_search import BookSearch
from library.tests.factories import owner


class ListsInSearchAndRenderingMixin:
    client: Client

    def setUp(self):
        import datetime

        from library.models import Book, Review
        from library.services import lists

        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

        def make(title, description=""):
            book = Book(title=title, author="Author", description=description)
            book.save()
            return book

        self.make = make
        self.horror_read = make("Alpha")
        self.horror_unread = make("Beta")
        self.scifi = make("Gamma")
        self.none = make("Delta")
        Review.objects.create(book=self.horror_read, date_read=datetime.date(2024, 1, 1), rating=5, user=owner())

        self.horror = lists.create_list(owner(), "Weird Horror")
        self.sci_fi = lists.create_list(owner(), "Sci Fi")
        lists.add_books(self.horror, [self.horror_read.pk, self.horror_unread.pk])
        lists.add_books(self.sci_fi, [self.scifi.pk])


class TestListSearch(ListsInSearchAndRenderingMixin, TestCase):
    def _titles(self, query):
        from library.models import Book

        return sorted(Book.objects.search(query, owner().pk).values_list("title", flat=True))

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

        third = lists.create_list(owner(), "Third")
        lists.add_books(self.sci_fi, [self.horror_read.pk, self.horror_unread.pk])
        lists.add_books(third, [self.horror_read.pk])
        self.assertEqual(self._titles("@weird-horror & @sci-fi & @third"), ["Alpha"])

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

    def test_plain_term_does_not_match_list_names(self):
        self.assertEqual(self._titles("horror"), [])

    def test_another_persons_list_is_not_found_by_its_slug(self):
        from django.contrib.auth.models import User

        from .factories import make_list

        make_list("Weird Horror", [self.none], user=User.objects.create_user("other"))
        self.assertEqual(self._titles("@weird-horror"), ["Alpha", "Beta"])

    def test_search_help_documents_list_syntax(self):

        self.assertIn("@list-name", BookSearch.__doc__ or "")


class TestListChips(ListsInSearchAndRenderingMixin, TestCase):
    def test_grid_shows_chips_linking_to_search(self):

        response = self.client.get(reverse("library:book_list"))
        self.assertContains(response, 'href="/library/?search=%40weird-horror"><span>Weird Horror</span></a>', count=2)
        self.assertContains(response, 'href="/library/?search=%40sci-fi"', count=1)

    def test_chip_href_actually_filters_the_grid(self):

        response = self.client.get(reverse("library:book_list"), {"search": "@sci-fi"})
        self.assertContains(response, "Gamma")
        self.assertNotContains(response, "Alpha")

    def test_detail_shows_lists_as_pills_not_description_chips(self):

        self.horror_read.description = "A story."
        self.horror_read.save()
        response = self.client.get(reverse("library:book_detail", args=(self.horror_read.pk,)))
        self.assertContains(response, "A story.")
        self.assertContains(response, "list-pill")
        self.assertNotContains(response, "list-chips")

    def test_book_without_lists_has_no_chip_paragraph(self):

        response = self.client.get(reverse("library:book_detail", args=(self.none.pk,)))
        self.assertNotContains(response, "list-chips")

    def test_stray_hash_word_in_description_is_not_a_heading_or_link(self):

        self.none.description = "Read this #fiction book"
        self.none.save()
        response = self.client.get(reverse("library:book_detail", args=(self.none.pk,)))
        self.assertContains(response, "Read this #fiction book")
        self.assertNotContains(response, "<h1>")
