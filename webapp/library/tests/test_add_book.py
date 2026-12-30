from typing import Any
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from library.models import Book, TaskProgress
from webapp.harness import run_tasks

from .factories import make_book
from .test_task_progress import person


class AddABookTests(TestCase):
    def setUp(self) -> None:
        self.me = person("u")
        self.client.force_login(self.me)
        self.url = reverse("library:book_new")

    def post(self, **data: str) -> Any:
        return self.client.post(self.url, {"collect_missing_attributes": "on", **data})

    def test_a_blank_form_queues_nothing_and_says_what_is_needed(self) -> None:
        for data in ({}, {"title": "  "}, {"isbn": "9780306406157", "collect_missing_attributes": ""}):
            with self.subTest(data=data):
                response = self.post(**data)

                self.assertContains(response, "Enter a title, or an ISBN or Goodreads id")
                self.assertContains(response, "autofocus")
        self.assertFalse(TaskProgress.objects.exists())

    def test_an_error_in_a_folded_field_opens_the_fold(self) -> None:
        response = self.post(title="Made", language_code="english")

        self.assertContains(response, "<details open>")
        self.assertContains(response, "autofocus")

    def fail_a_lookup(self, found: dict[str, str] | None) -> None:
        self.post(isbn="9780306406157", purchase_date="2024-02-03", purchase_price="12.50")
        with patch("library.services.book_creation.BookInfoProvider") as provider:
            answer = provider.return_value.get_book_info
            if found is None:
                answer.return_value = None
            else:
                answer.return_value.as_dict.return_value = found
            run_tasks()

    def test_a_lookup_without_a_title_saves_no_book_and_keeps_the_draft(self) -> None:
        for found in (None, {"author": "Somebody"}):
            with self.subTest(found=found):
                TaskProgress.objects.all().delete()
                self.fail_a_lookup(found)
                progress = TaskProgress.objects.get()

                page = self.client.get(reverse("library:task_detail", args=(progress.pk,)))
                draft = self.client.get(self.url, {"draft": progress.pk})

                self.assertContains(page, f"?draft={progress.pk}")
                self.assertContains(draft, 'value="9780306406157"')
                self.assertContains(draft, 'value="12.50"')
                self.assertFalse(Book.objects.exists())

    def test_a_draft_is_only_for_who_started_it(self) -> None:
        self.fail_a_lookup(None)
        self.client.force_login(person("other"))

        response = self.client.get(self.url, {"draft": TaskProgress.objects.get().pk})

        self.assertNotContains(response, "9780306406157")

    def test_an_old_untitled_book_can_still_be_opened(self) -> None:
        book = make_book(title="")

        self.assertContains(self.client.get(reverse("library:book_list")), "Untitled")
        self.assertContains(self.client.get(reverse("library:book_detail", args=(book.pk,))), "Untitled")
