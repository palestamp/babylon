from typing import Any
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from library.models import Book, TaskProgress
from library.services import task_progress
from webapp.harness import run_tasks

from .test_task_progress import person


class RetryTests(TestCase):
    def setUp(self) -> None:
        self.client.force_login(person("u"))

    def post(self, **data: str) -> Any:
        return self.client.post(reverse("library:book_new"), {"title": "Once", "submission": "a" * 32, **data})

    def run_worker(self, **failing: Any) -> None:
        with (
            patch("library.services.book_creation.refresh_cover", **failing) as cover,
            patch("library.services.book_creation.refresh_embedding"),
        ):
            run_tasks()
        self.covers = cover.call_count

    def retry(self) -> None:
        self.client.post(reverse("library:task_retry", args=(TaskProgress.objects.get().pk,)))

    def page(self) -> Any:
        return self.client.get(reverse("library:task_detail", args=(TaskProgress.objects.get().pk,)))

    def test_the_same_form_twice_is_one_book_and_a_new_form_another(self) -> None:
        first, again = self.post(), self.post()
        self.run_worker()
        back = self.post()

        self.assertEqual(first["Location"], again["Location"])
        self.assertEqual(first["Location"], back["Location"])
        self.assertEqual(Book.objects.count(), 1)

        self.post(submission="b" * 32, another_copy="on")  # a second copy
        self.run_worker()
        self.assertEqual(Book.objects.count(), 2)

    def test_a_stop_after_the_save_resumes_the_saved_book(self) -> None:
        self.post()
        self.run_worker(side_effect=RuntimeError("killed"))
        book = Book.objects.get()

        self.assertContains(self.page(), reverse("library:book_detail", args=(book.pk,)))
        self.retry()
        self.run_worker()

        self.assertEqual(list(Book.objects.all()), [book])
        self.assertEqual(self.covers, 1)  # it had none
        self.assertRedirects(
            self.page(), reverse("library:book_detail", args=(book.pk,)), fetch_redirect_response=False
        )

    def test_a_stop_before_the_save_tries_again_from_the_start(self) -> None:
        self.post()
        with patch("library.services.book_creation.Book.save", side_effect=RuntimeError("killed")):
            self.run_worker()
        self.assertFalse(Book.objects.exists())

        self.retry()
        self.run_worker()

        self.assertEqual(Book.objects.count(), 1)

    def test_an_older_attempt_saves_nothing(self) -> None:
        self.post()
        TaskProgress.objects.update(result_id="newer")
        writer = task_progress.ProgressWriter(TaskProgress.objects.get().pk, "older")

        writer.write("late")
        with self.assertRaises(task_progress.Superseded):
            writer.saved(Book.objects.create(title="Late"))

        self.assertEqual(TaskProgress.objects.get().messages, [])

    def test_a_deleted_book_can_be_added_again(self) -> None:
        self.post()
        self.run_worker()
        Book.objects.all().delete()

        self.post()
        self.run_worker()

        self.assertEqual(Book.objects.count(), 1)

    def test_only_the_starter_may_retry(self) -> None:
        self.post()
        self.run_worker(side_effect=RuntimeError("killed"))
        url = reverse("library:task_retry", args=(TaskProgress.objects.get().pk,))
        self.client.force_login(person("other"))

        self.assertEqual(self.client.post(url).status_code, 404)
