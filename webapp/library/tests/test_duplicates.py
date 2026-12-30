from typing import Any
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from library.models import Book, TaskProgress
from library.services.isbn import books_with, spellings
from webapp.harness import run_tasks

from .factories import make_book
from .test_task_progress import person


class IsbnTests(TestCase):
    def test_an_edition_is_found_however_its_isbn_is_written(self) -> None:
        self.assertEqual(spellings("0-306-40615-2"), ["0306406152", "9780306406157"])
        self.assertEqual(spellings("978 0 8044 2957 3"), ["9780804429573", "080442957X"])
        self.assertEqual(spellings("9791234567896"), ["9791234567896"])
        self.assertEqual(spellings(" "), [])
        book = make_book(isbn="0306406152")
        self.assertEqual(books_with("978-0306406157"), [book])
        self.assertEqual(books_with(None), [])


class AnotherCopyTests(TestCase):
    def setUp(self) -> None:
        self.client.force_login(person("u"))
        self.first = make_book(title="The first copy", isbn="9780306406157")
        self.url = reverse("library:book_new")

    def post(self, **data: str) -> Any:
        return self.client.post(self.url, {"title": "Again", **data})

    def run_worker(self) -> None:
        with (
            patch("library.services.book_creation.refresh_cover"),
            patch("library.services.book_creation.refresh_embedding"),
        ):
            run_tasks()

    def test_a_known_isbn_is_offered_instead_of_added(self) -> None:
        response = self.post(isbn="0-306-40615-2")

        self.assertContains(response, reverse("library:book_detail", args=(self.first.pk,)))
        self.assertContains(response, "add another copy")
        self.assertFalse(TaskProgress.objects.exists())

    def test_another_copy_is_added_when_asked_for(self) -> None:
        self.post(isbn="9780306406157", another_copy="on")
        self.run_worker()

        self.assertEqual(Book.objects.filter(isbn="9780306406157").count(), 2)

    def test_an_isbn_only_the_lookup_knows_stops_the_worker(self) -> None:
        self.post(goodreads_id="5", collect_missing_attributes="on")
        with patch("library.services.book_creation.BookInfoProvider") as provider:
            provider.return_value.get_book_info.return_value.as_dict.return_value = {"isbn": "0306406152"}
            self.run_worker()

        self.assertEqual(Book.objects.count(), 1)
        self.assertIn("in the library already", TaskProgress.objects.get().error)
