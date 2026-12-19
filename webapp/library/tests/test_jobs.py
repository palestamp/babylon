from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from library.models import Book, Job
from library.services import jobs
from library.services.jobs import JobError, JobOutcome, JobProgress


class TestRunJob(TestCase):
    def _job(self):
        return Job.objects.create(kind="test")

    def test_success_records_outcome_and_progress(self):
        job = self._job()

        def work(progress: JobProgress) -> JobOutcome:
            progress.write("one")
            progress.write("two")
            return JobOutcome("/done", ["careful"])

        jobs.run_job(job.pk, work)

        job.refresh_from_db()
        self.assertEqual(job.status, Job.Status.DONE)
        self.assertEqual((job.messages, job.warnings, job.redirect_url), (["one", "two"], ["careful"], "/done"))

    def test_job_error_message_is_shown(self):
        job = self._job()

        def work(progress: JobProgress) -> JobOutcome:
            raise JobError("nope")

        jobs.run_job(job.pk, work)

        job.refresh_from_db()
        self.assertEqual((job.status, job.error), (Job.Status.FAILED, "nope"))

    def test_unexpected_exception_fails_with_generic_message(self):
        job = self._job()

        def work(progress: JobProgress) -> JobOutcome:
            raise RuntimeError("secret detail")

        with self.assertLogs("library.services.jobs", "ERROR"):
            jobs.run_job(job.pk, work)

        job.refresh_from_db()
        self.assertEqual((job.status, job.error), (Job.Status.FAILED, jobs.FAILED))


class TestStaleAndPurge(TestCase):
    def _old(self, status, **kwargs):
        job = Job.objects.create(kind="test", status=status)
        Job.objects.filter(pk=job.pk).update(updated_at=timezone.now() - timedelta(hours=kwargs.get("hours", 2)))
        return job

    def test_interrupted_job_is_failed_on_read(self):
        user = get_user_model().objects.create_superuser("u", password="p")
        job = Job.objects.create(kind="test", user=user, status=Job.Status.RUNNING)
        Job.objects.filter(pk=job.pk).update(updated_at=timezone.now() - timedelta(hours=1))

        read = jobs.get_job(job.pk, user)

        assert read is not None
        self.assertEqual((read.status, read.error), (Job.Status.FAILED, jobs.INTERRUPTED))

    def test_fresh_running_job_is_left_alone(self):
        user = get_user_model().objects.create_superuser("u", password="p")
        job = Job.objects.create(kind="test", user=user, status=Job.Status.RUNNING)
        read = jobs.get_job(job.pk, user)
        assert read is not None
        self.assertEqual(read.status, Job.Status.RUNNING)

    def test_other_users_job_is_hidden(self):
        owner = get_user_model().objects.create_superuser("a", password="p")
        other = get_user_model().objects.create_superuser("b", password="p")
        job = Job.objects.create(kind="test", user=owner)
        self.assertIsNone(jobs.get_job(job.pk, other))

    def test_purge_deletes_only_old_finished_jobs(self):
        old_done = self._old(Job.Status.DONE, hours=48)
        recent_done = self._old(Job.Status.DONE, hours=1)
        stuck = self._old(Job.Status.RUNNING, hours=48)

        jobs.purge_jobs()

        self.assertFalse(Job.objects.filter(pk=old_done.pk).exists())
        self.assertTrue(Job.objects.filter(pk=recent_done.pk).exists())
        # An interrupted job is failed first, then kept for the retention period.
        self.assertEqual(Job.objects.get(pk=stuck.pk).status, Job.Status.FAILED)


@override_settings(JOBS_EAGER=True)
class TestBookNewView(TestCase):
    def setUp(self):
        get_user_model().objects.create_superuser("u", password="p")
        self.client.login(username="u", password="p")

    def _post(self, **extra):
        data = {"title": "Made", "author": "Me", "collect_missing_attributes": "", **extra}
        with (
            patch("library.services.book_creation.refresh_cover"),
            patch("library.services.book_creation.refresh_embedding"),
        ):
            return self.client.post(reverse("library:book_new"), data)

    def test_post_redirects_to_job_page_and_creates_the_book(self):
        response = self._post()

        job = Job.objects.get()
        self.assertRedirects(response, reverse("library:job_detail", args=(job.pk,)), fetch_redirect_response=False)
        self.assertEqual(Book.objects.get().title, "Made")

    def test_invalid_form_starts_no_job(self):
        response = self._post(image_link="not a url")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Job.objects.count(), 0)

    def test_status_redirects_when_done_and_forwards_warnings(self):
        self._post()
        job = Job.objects.get()
        Job.objects.filter(pk=job.pk).update(warnings=["Heads up"])

        response = self.client.get(reverse("library:job_status", args=(job.pk,)))

        self.assertEqual(response["HX-Redirect"], reverse("library:book_detail", args=(Book.objects.get().pk,)))
        self.assertEqual([str(m) for m in get_messages(response.wsgi_request)], ["Heads up"])

    def test_job_page_of_finished_job_redirects(self):
        self._post()
        job = Job.objects.get()
        response = self.client.get(reverse("library:job_detail", args=(job.pk,)))
        self.assertRedirects(response, job.redirect_url)

    def test_status_while_running_keeps_polling(self):
        job = Job.objects.create(kind="test", user=get_user_model().objects.get(), messages=["Searching..."])
        response = self.client.get(reverse("library:job_status", args=(job.pk,)))
        self.assertContains(response, "Searching...")
        self.assertContains(response, "hx-get")
        self.assertNotIn("HX-Redirect", response)

    def test_failed_job_shows_error_and_stops_polling(self):
        job = Job.objects.create(
            kind="test", user=get_user_model().objects.get(), status=Job.Status.FAILED, error="Broke"
        )
        response = self.client.get(reverse("library:job_status", args=(job.pk,)))
        self.assertContains(response, "Broke")
        self.assertNotContains(response, "hx-get")

    def test_unknown_job_is_404(self):
        self.assertEqual(self.client.get(reverse("library:job_detail", args=("0" * 32,))).status_code, 404)
        self.assertEqual(self.client.get(reverse("library:job_status", args=("0" * 32,))).status_code, 404)
