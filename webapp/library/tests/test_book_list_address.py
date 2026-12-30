from django.test import TestCase
from django.urls import reverse

from .factories import make_book
from .test_task_progress import person


class AddressTests(TestCase):
    """The address, the count, the filters and the results of the library page say the same search."""

    def setUp(self) -> None:
        self.client.force_login(person("u"))
        self.url = reverse("library:book_list")

    def test_a_search_brings_its_address_count_and_filters(self) -> None:
        make_book(title="Dune", language_code="en")

        response = self.client.get(self.url, {"search": " #missing:isbn & dune "}, HTTP_HX_REQUEST="true")

        self.assertEqual(response["HX-Replace-Url"], f"{self.url}?search=%23missing%3Aisbn+%26+dune")
        self.assertContains(response, 'id="book-filters"')
        self.assertContains(response, 'id="book-count"')
        self.assertEqual(self.client.get(self.url, HTTP_HX_REQUEST="true")["HX-Replace-Url"], self.url)

    def test_the_matching_filter_is_active(self) -> None:
        response = self.client.get(self.url, {"search": "#sold"}, HTTP_HX_REQUEST="true")

        self.assertEqual(response.context["more_active"], "sold")
        self.assertContains(response, 'aria-current="page">sold</a>')

    def test_a_further_page_brings_only_books(self) -> None:
        for number in range(60):
            make_book(title=f"Book {number}")

        response = self.client.get(self.url, {"page": 2}, HTTP_HX_REQUEST="true")

        self.assertNotIn("HX-Replace-Url", response)
        self.assertNotContains(response, "book-filters")
        self.assertNotContains(response, "book-count")

    def test_the_page_and_its_results_are_cached_apart(self) -> None:
        self.assertIn("HX-Request", self.client.get(self.url)["Vary"])
        self.assertIn("HX-Request", self.client.get(self.url, HTTP_HX_REQUEST="true")["Vary"])
        restored = self.client.get(self.url, HTTP_HX_REQUEST="true", HTTP_HX_HISTORY_RESTORE_REQUEST="true")
        self.assertContains(restored, "<html")
