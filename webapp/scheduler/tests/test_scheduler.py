from datetime import datetime, time, timedelta
from io import StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.tasks import task
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from scheduler import runner
from scheduler.models import Heartbeat, ScheduledJob
from webapp.scheduled_tasks import ScheduledTask

AMS = ZoneInfo("Europe/Amsterdam")
Status = ScheduledJob.Status
ran: list[str] = []


@task
def good() -> str:
    ran.append("good")
    return "Deleted 3 things."


@task
def bad() -> str:
    ran.append("bad")
    raise ValueError("no such calendar")


TASKS = {
    "bad": ScheduledTask(bad, "Always fails", every_minutes=5),
    "good": ScheduledTask(good, "Always works", daily_at=time(3)),
}


def at(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=AMS)


class NextRunTests(SimpleTestCase):
    def test_every_so_many_minutes_counts_from_the_last_start(self) -> None:
        job = ScheduledJob(every_minutes=5, last_started=at(12, 20, 10))

        self.assertFalse(job.is_due(at(12, 20, 10, 4)))
        self.assertTrue(job.is_due(at(12, 20, 10, 5)))

    def test_daily_is_the_first_such_time_after_the_last_start(self) -> None:
        for started, expected in (
            (at(12, 20, 3, 0), at(12, 21, 3)),  # on time
            (at(12, 20, 15, 26), at(12, 21, 3)),  # made up late, or asked for: the time stays 03:00
            (at(12, 20, 1), at(12, 20, 3)),
            (at(10, 24, 3), at(10, 25, 3)),  # the night the clocks go back
            (at(3, 28, 3), at(3, 29, 3)),  # and forward
        ):
            with self.subTest(started=started):
                job = ScheduledJob(daily_at=time(3), last_started=started)
                self.assertEqual(job.next_run(started), expected)

    def test_a_run_missed_while_down_is_due_at_once(self) -> None:
        job = ScheduledJob(daily_at=time(3), last_started=at(12, 17, 3))

        self.assertTrue(job.is_due(at(12, 20, 9)))

    def test_a_new_job_is_due_and_one_that_is_off_is_not_unless_asked_for(self) -> None:
        now = at(12, 20, 9)

        self.assertTrue(ScheduledJob(daily_at=time(3)).is_due(now))
        self.assertIsNone(ScheduledJob(daily_at=time(3), enabled=False).next_run(now))
        self.assertTrue(ScheduledJob(daily_at=time(3), enabled=False, run_requested_at=now).is_due(now))


class SchedulerCase(TestCase):
    def setUp(self) -> None:
        ran.clear()
        for module in ("scheduler.runner", "scheduler.admin"):
            patcher = patch(f"{module}.scheduled_tasks", return_value=TASKS)
            patcher.start()
            self.addCleanup(patcher.stop)
        runner.register()

    def job(self, name: str) -> ScheduledJob:
        return ScheduledJob.objects.get(name=name)


class RunnerTests(SchedulerCase):
    def test_a_round_runs_what_is_due_and_one_failure_stops_nothing(self) -> None:
        with self.assertLogs("django.tasks", "ERROR"):
            self.assertEqual(runner.tick(), ["bad", "good"])

        self.assertEqual(ran, ["bad", "good"])
        good_job, bad_job = self.job("good"), self.job("bad")
        self.assertEqual((good_job.last_status, good_job.last_output), (Status.OK, "Deleted 3 things."))
        self.assertEqual((bad_job.last_status, bad_job.last_output), (Status.FAILED, "ValueError: no such calendar"))
        self.assertIsNotNone(bad_job.last_finished)
        self.assertEqual(runner.tick(), [])  # nothing is due again yet

    def test_a_request_is_served_once_and_also_when_the_job_is_off(self) -> None:
        now = timezone.now()
        ScheduledJob.objects.update(enabled=False, last_started=now)
        ScheduledJob.objects.filter(name="good").update(run_requested_at=now)

        self.assertEqual(runner.tick(), ["good"])
        self.assertEqual(runner.tick(), [])

    def test_a_job_is_run_by_one_scheduler_only(self) -> None:
        mine, theirs = self.job("good"), self.job("good")

        self.assertTrue(runner.run(mine))
        self.assertFalse(runner.run(theirs))
        self.assertEqual(ran, ["good"])

    @override_settings(TASKS={"default": {"BACKEND": "django.tasks.backends.dummy.DummyBackend"}})
    def test_a_backend_that_only_queues_is_reported(self) -> None:
        with self.assertLogs("scheduler.runner", "ERROR"):
            runner.run(self.job("good"))

        self.assertEqual(self.job("good").last_status, Status.FAILED)
        self.assertIn("ImmediateBackend", self.job("good").last_output)

    def test_registering_keeps_your_schedule_and_follows_the_code(self) -> None:
        ScheduledJob.objects.filter(name="good").update(daily_at=None, every_minutes=90, enabled=False)
        ScheduledJob.objects.filter(name="bad").update(last_status=Status.RUNNING)
        ScheduledJob.objects.create(name="gone", every_minutes=1)

        runner.register()

        self.assertEqual(set(ScheduledJob.objects.values_list("name", flat=True)), {"bad", "good"})
        self.assertEqual((self.job("good").every_minutes, self.job("good").enabled), (90, False))
        self.assertEqual(
            (self.job("bad").last_status, self.job("bad").last_output), (Status.FAILED, runner.INTERRUPTED)
        )

    def test_a_job_has_exactly_one_schedule(self) -> None:
        for fields in ({}, {"every_minutes": 5, "daily_at": time(3)}, {"every_minutes": 0}):
            with self.subTest(fields=fields), self.assertRaises(IntegrityError), transaction.atomic():
                ScheduledJob.objects.create(name="x", **fields)

    def test_the_command_runs_one_round(self) -> None:
        ScheduledJob.objects.filter(name="bad").update(enabled=False)
        out = StringIO()

        call_command("run_scheduler", "--once", stdout=out)

        self.assertEqual(out.getvalue().strip(), "Ran: good.")

    def test_the_command_goes_on_after_a_failed_round(self) -> None:
        stop = KeyboardInterrupt
        with (
            patch("scheduler.runner.tick", side_effect=[IntegrityError("locked"), []]) as tick,
            patch("time.sleep", side_effect=[None, stop]),
            self.assertLogs("scheduler", "ERROR"),
            self.assertRaises(stop),
        ):
            call_command("run_scheduler")

        self.assertEqual(tick.call_count, 2)


class AdminTests(SchedulerCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.list_url = reverse("admin:scheduler_scheduledjob_changelist")

    def test_the_list_shows_each_job_and_whether_the_scheduler_runs(self) -> None:
        self.assertContains(self.client.get(self.list_url), "The scheduler has never run.")
        with self.assertLogs("django.tasks", "ERROR"):
            runner.tick()

        page = self.client.get(self.list_url)
        for text in ("Always works", "daily at 03:00", "every 5 min", "Deleted 3 things.", "no such calendar"):
            self.assertContains(page, text)
        self.assertNotContains(page, "The scheduler")

        Heartbeat.objects.update(seen_at=timezone.now() - timedelta(hours=2))
        self.assertContains(self.client.get(self.list_url), "The scheduler was last seen at")

    def test_run_now_only_asks_the_scheduler(self) -> None:
        ScheduledJob.objects.update(last_started=timezone.now())
        data = {"action": "run_now", "_selected_action": [self.job("good").pk]}

        page = self.client.post(self.list_url, data, follow=True)

        self.assertContains(page, "1 job(s) will run within a minute.")
        self.assertEqual(ran, [])
        self.assertEqual(runner.tick(), ["good"])

    def test_the_schedule_is_changed_in_the_form_and_checked(self) -> None:
        url = reverse("admin:scheduler_scheduledjob_change", args=[self.job("good").pk])

        both = self.client.post(url, {"enabled": "on", "every_minutes": "10", "daily_at": "04:30"})
        self.assertContains(both, "Set either")
        self.client.post(url, {"enabled": "on", "every_minutes": "", "daily_at": "04:30"})

        self.assertEqual(self.job("good").daily_at, time(4, 30))

    def test_jobs_are_neither_added_nor_deleted(self) -> None:
        self.assertEqual(self.client.get(reverse("admin:scheduler_scheduledjob_add")).status_code, 403)
        delete = reverse("admin:scheduler_scheduledjob_delete", args=[self.job("good").pk])
        self.assertEqual(self.client.post(delete, {"post": "yes"}).status_code, 403)
