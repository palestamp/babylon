"""A delete never takes away what someone else recorded."""

from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from library.models import Book, ListAssignment, Review, Work, WorkRead
from library.services import lists
from library.services.deletion import REFUSAL
from library.tests.factories import make_book, make_review, read_work


class DeletionTests(TestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_superuser("owner", password="pw")
        self.other = User.objects.create_user("other", is_active=False)  # their rows count however they stand
        self.client.force_login(self.owner)
        self.book = make_book("Shared")
        self.work = Work.objects.create(book=self.book, title="Part")

    def recorded(self) -> tuple[int, ...]:
        return tuple(model.objects.count() for model in (Book, Work, Review, ListAssignment, WorkRead))

    def assert_refused(self, *routes: str) -> None:
        before = self.recorded()
        urls = {
            "book": reverse("library:book_delete", args=[self.book.pk]),
            "work": reverse("library:work_delete", args=[self.book.pk, self.work.pk]),
        }
        for route in routes:
            with self.subTest(route):
                response = self.client.delete(urls[route])

                self.assertEqual((response.status_code, response.content.decode()), (409, REFUSAL))
                self.assertEqual(self.recorded(), before)

    def test_someone_elses_review_keeps_the_book(self) -> None:
        make_review(self.book, date_read=date(2024, 1, 1), user=self.other)

        self.assert_refused("book")

    def test_someone_elses_list_keeps_the_book(self) -> None:
        lists.add_books(lists.create_list(self.other, "Theirs"), [self.book.pk])

        self.assert_refused("book")

    def test_someone_elses_read_keeps_the_work_and_its_book(self) -> None:
        read_work(self.work, date(2024, 1, 1), user=self.other)

        self.assert_refused("book", "work")

    def test_your_own_history_goes_with_it_and_you_are_told_first(self) -> None:
        make_review(self.book, date_read=date(2024, 1, 1), user=self.owner)
        read_work(self.work, date(2024, 1, 1), user=self.owner)

        page = self.client.get(reverse("library:book_detail", args=[self.book.pk]))
        self.assertContains(page, "This also deletes your reviews")
        self.client.delete(reverse("library:book_delete", args=[self.book.pk]))

        self.assertEqual(self.recorded(), (0, 0, 0, 0, 0))

    def test_an_empty_mistake_is_deleted_without_more_ado(self) -> None:
        page = self.client.get(reverse("library:book_detail", args=[self.book.pk]))
        self.assertNotContains(page, "This also deletes")

        self.client.delete(reverse("library:work_delete", args=[self.book.pk, self.work.pk]))
        self.client.delete(reverse("library:book_delete", args=[self.book.pk]))

        self.assertEqual(self.recorded(), (0, 0, 0, 0, 0))
