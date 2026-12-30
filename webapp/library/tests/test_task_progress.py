from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.tasks import TaskResultStatus, task
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django_tasks_db.models import DBTaskResult

from library.models import Book, TaskProgress
from library.services import task_progress
from webapp.background import TaskInterrupted
from webapp.harness import run_tasks


@task
def talk(progress_id: str, ending: str) -> dict[str, Any]:
    with task_progress.reporting(progress_id) as progress:
        progress.write("one")
        progress.write("two")
        if ending == "known":
            raise task_progress.UserFacingError("nope")
        if ending == "unknown":
            raise RuntimeError("secret detail")
        return task_progress.outcome("/done", ["careful"])


def person(name: str) -> User:
    return get_user_model().objects.create_superuser(name, password="p")


class TestProgress(TestCase):
    def setUp(self) -> None:
        self.user = person("a")

    def state(self, progress: TaskProgress) -> task_progress.State:
        state = task_progress.state_of(progress.pk, self.user)
        assert state is not None
        return state

    def test_success_has_the_messages_and_the_outcome(self) -> None:
        progress = task_progress.start(self.user, talk, "well")
        self.assertTrue(self.state(progress).is_waiting)

        run_tasks()

        state = self.state(progress)
        self.assertEqual((state.is_active, state.is_done, state.error), (False, True, ""))
        self.assertEqual(
            (state.progress.messages, state.warnings, state.redirect_url), (["one", "two"], ["careful"], "/done")
        )

    def test_only_an_error_meant_for_people_is_shown(self) -> None:
        for ending, shown in (("known", "nope"), ("unknown", task_progress.FAILED)):
            with self.subTest(ending=ending), self.assertLogs("django.tasks", "ERROR"):
                progress = task_progress.start(self.user, talk, ending)
                run_tasks()
                state = self.state(progress)
                self.assertEqual((state.is_active, state.is_done, state.error), (False, False, shown))

    def test_an_interrupted_task_says_so(self) -> None:
        progress = task_progress.start(self.user, talk, "well")
        DBTaskResult.objects.get().set_failed(TaskInterrupted("stopped"))

        self.assertEqual(self.state(progress).error, task_progress.INTERRUPTED)

    def test_somebody_else_s_or_a_forgotten_task_is_hidden(self) -> None:
        progress = task_progress.start(self.user, talk, "well")

        self.assertIsNone(task_progress.state_of(progress.pk, person("b")))
        DBTaskResult.objects.all().delete()
        self.assertIsNone(task_progress.state_of(progress.pk, self.user))

    def test_purge_forgets_only_old_ones(self) -> None:
        old, recent = (task_progress.start(self.user, talk, "well") for _ in range(2))
        TaskProgress.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=2))

        self.assertEqual(task_progress.purge(), 1)
        self.assertEqual(TaskProgress.objects.get(), recent)


class TestBookNewView(TestCase):
    def setUp(self) -> None:
        self.client.force_login(person("u"))

    def _post(self, **extra: str) -> Any:
        data = {"title": "Made", "author": "Me", "purchase_date": "2024-02-03", "purchase_price": "15.00", **extra}
        return self.client.post(reverse("library:book_new"), data)

    def _run(self) -> None:
        with (
            patch("library.services.book_creation.refresh_cover"),
            patch("library.services.book_creation.refresh_embedding"),
        ):
            run_tasks()

    def _url(self, name: str) -> str:
        return reverse(f"library:{name}", args=(TaskProgress.objects.get().pk,))

    def test_post_redirects_to_the_task_page_and_the_worker_creates_the_book(self) -> None:
        response = self._post()

        self.assertRedirects(response, self._url("task_detail"), fetch_redirect_response=False)
        self.assertEqual(Book.objects.count(), 0)
        self._run()
        book = Book.objects.get()
        self.assertEqual((book.title, str(book.purchase_date), book.purchase_price), ("Made", "2024-02-03", 1500))

    def test_only_the_form_s_own_fields_are_stored_with_the_task(self) -> None:
        self._post(csrfmiddlewaretoken="secret", other="x")

        submitted = DBTaskResult.objects.get().args_kwargs["args"][1]
        self.assertEqual(set(submitted), {"title", "author", "purchase_date", "purchase_price"})

    def test_invalid_form_starts_no_task(self) -> None:
        response = self._post(image_link="not a url")

        self.assertEqual(response.status_code, 200)
        self.assertEqual((TaskProgress.objects.count(), DBTaskResult.objects.count()), (0, 0))

    def test_status_redirects_when_done_and_forwards_warnings(self) -> None:
        self._post()
        self._run()
        book_url = reverse("library:book_detail", args=(Book.objects.get().pk,))
        DBTaskResult.objects.update(return_value=task_progress.outcome(book_url, ["Heads up"]))

        response = self.client.get(self._url("task_status"))

        self.assertEqual(response["HX-Redirect"], book_url)
        self.assertEqual([str(m) for m in get_messages(response.wsgi_request)], ["Heads up"])
        self.assertRedirects(self.client.get(self._url("task_detail")), book_url)

    def test_the_page_polls_until_the_task_has_ended(self) -> None:
        self._post()
        self.assertContains(self.client.get(self._url("task_detail")), "Waiting to start...")
        DBTaskResult.objects.update(status=TaskResultStatus.RUNNING)
        self.assertContains(self.client.get(self._url("task_status")), "Working...")
        TaskProgress.objects.update(messages=["Searching..."], error="Broke")

        running = self.client.get(self._url("task_status"))
        self.assertContains(running, "Searching...")
        self.assertContains(running, "hx-get")
        self.assertNotIn("HX-Redirect", running)

        DBTaskResult.objects.get().set_failed(RuntimeError("x"))
        failed = self.client.get(self._url("task_status"))
        self.assertContains(failed, "Broke")
        self.assertNotContains(failed, "hx-get")

    def test_unknown_task_is_404(self) -> None:
        for name in ("task_detail", "task_status"):
            self.assertEqual(self.client.get(reverse(f"library:{name}", args=("0" * 32,))).status_code, 404)
