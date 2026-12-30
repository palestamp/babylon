import threading
from datetime import datetime, time, timedelta
from io import StringIO
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.tasks import TaskResultStatus, task
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from django_tasks_db.models import DBTaskResult

from tasks import scheduling, worker
from tasks.display import age, result_line, when
from tasks.models import Heartbeat, ScheduledTask
from webapp.background import Schedule, title_of

AMS = ZoneInfo("Europe/Amsterdam")
ran: list[str] = []


@task
def good() -> str:
    ran.append("good")
    return "Deleted 3 things."


@task
def bad() -> str:
    ran.append("bad")
    raise ValueError("no such calendar")


@task(priority=10)
def urgent() -> None:
    ran.append("urgent")


SCHEDULES = {
    "bad": Schedule(bad, "Always fails", title="The bad one", every_minutes=5),
    "good": Schedule(good, "Always works", title="A good one", daily_at=time(3)),
}


def at(month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=AMS)


class WordingTests(SimpleTestCase):
    def test_a_result_is_one_line_without_the_modules_of_an_exception(self) -> None:
        traceback = "Traceback:\n  ...\nplanner.google.client.GoogleError: no access. See a.b: c"
        self.assertEqual(result_line(None, traceback), "GoogleError: no access. See a.b: c")
        self.assertEqual(result_line({"redirect_url": "/x", "warnings": []}, ""), "Done")
        self.assertEqual(
            result_line({"redirect_url": "/x", "warnings": ["No cover", "No works"]}, ""), "No cover; No works"
        )
        self.assertEqual(result_line(None, ""), "–")

    def test_times_and_ages(self) -> None:
        self.assertEqual(when(at(12, 30, 3)), "Wed 30 Dec 03:00")
        self.assertEqual(when(at(12, 30, 3), year=True), "Wed 30 Dec 2026 03:00")
        for since, expected in ((at(12, 30, 2, 59), "1 min"), (at(12, 29, 3), "24 h"), (at(12, 20, 3), "10 days")):
            self.assertEqual(age(since, at(12, 30, 3)), expected)

    def test_a_task_without_a_schedule_is_called_by_its_function(self) -> None:
        self.assertEqual(title_of("estimate_meal"), "Estimate meal")


class NextRunTests(SimpleTestCase):
    def test_every_so_many_minutes_counts_from_the_last_start(self) -> None:
        row = ScheduledTask(every_minutes=5, last_enqueued_at=at(12, 20, 10))

        self.assertFalse(row.is_due(at(12, 20, 10, 4)))
        self.assertTrue(row.is_due(at(12, 20, 10, 5)))

    def test_daily_is_the_first_such_time_after_the_last_start(self) -> None:
        for started, expected in (
            (at(12, 20, 3, 0), at(12, 21, 3)),  # on time
            (at(12, 20, 15, 26), at(12, 21, 3)),  # made up late, or asked for: the time stays 03:00
            (at(12, 20, 1), at(12, 20, 3)),
            (at(10, 24, 3), at(10, 25, 3)),  # the night the clocks go back
            (at(3, 28, 3), at(3, 29, 3)),  # and forward
        ):
            with self.subTest(started=started):
                row = ScheduledTask(daily_at=time(3), last_enqueued_at=started)
                self.assertEqual(row.next_run(started), expected)

    def test_a_run_missed_while_down_is_due_at_once(self) -> None:
        row = ScheduledTask(daily_at=time(3), last_enqueued_at=at(12, 17, 3))

        self.assertTrue(row.is_due(at(12, 20, 9)))

    def test_a_new_one_is_due_and_one_that_is_off_is_not(self) -> None:
        now = at(12, 20, 9)

        self.assertTrue(ScheduledTask(daily_at=time(3)).is_due(now))
        self.assertIsNone(ScheduledTask(daily_at=time(3), enabled=False).next_run(now))


class TasksCase(TestCase):
    def setUp(self) -> None:
        ran.clear()
        for module in ("tasks.scheduling", "tasks.admin", "webapp.background"):
            patcher = patch(f"{module}.schedules", return_value=SCHEDULES)
            patcher.start()
            self.addCleanup(patcher.stop)
        scheduling.register()

    def row(self, name: str) -> ScheduledTask:
        return ScheduledTask.objects.get(name=name)

    def outcome(self, name: str) -> str:
        result = scheduling.last_result(self.row(name))
        if result is None:
            return "–"
        if not result.is_finished:
            return result.status.value
        if result.errors:
            return result_line(None, result.errors[-1].traceback)
        return result_line(result.return_value, "")

    def run_once(self) -> list[str]:
        with self.assertLogs("django.tasks", "ERROR"):  # `bad` is due
            return worker.run_once()


class SchedulingTests(TasksCase):
    def test_what_is_due_runs_and_one_failure_stops_nothing(self) -> None:
        self.assertEqual(self.outcome("good"), "–")

        self.assertEqual(self.run_once(), ["bad", "good"])

        self.assertEqual(ran, ["bad", "good"])
        self.assertEqual(self.outcome("good"), "Deleted 3 things.")
        self.assertEqual(self.outcome("bad"), "ValueError: no such calendar")
        self.assertEqual(worker.run_once(), [])  # nothing is due again yet

    def test_one_that_still_waits_or_runs_is_not_enqueued_again(self) -> None:
        self.assertTrue(scheduling.enqueue(self.row("good")))
        self.assertEqual(self.outcome("good"), "READY")
        self.assertFalse(scheduling.enqueue(self.row("good")))

        DBTaskResult.objects.update(status=TaskResultStatus.RUNNING)
        self.assertEqual(self.outcome("good"), "RUNNING")
        self.assertFalse(scheduling.enqueue(self.row("good")))

    def test_a_pruned_result_is_no_obstacle(self) -> None:
        scheduling.enqueue(self.row("good"))
        DBTaskResult.objects.all().delete()

        self.assertEqual(self.outcome("good"), "–")
        self.assertTrue(scheduling.enqueue(self.row("good")))

    def test_registering_keeps_your_times_and_follows_the_code(self) -> None:
        ScheduledTask.objects.filter(name="good").update(daily_at=None, every_minutes=90, enabled=False)
        ScheduledTask.objects.create(name="gone", every_minutes=1)

        scheduling.register()

        self.assertEqual(set(ScheduledTask.objects.values_list("name", flat=True)), {"bad", "good"})
        self.assertEqual((self.row("good").every_minutes, self.row("good").enabled), (90, False))

    def test_a_row_has_exactly_one_schedule(self) -> None:
        wrong: list[tuple[int | None, time | None]] = [(None, None), (5, time(3)), (0, None)]
        for every, daily in wrong:
            with self.subTest(every=every), self.assertRaises(IntegrityError), transaction.atomic():
                ScheduledTask.objects.create(name="x", every_minutes=every, daily_at=daily)


class WorkerTests(TasksCase):
    def test_what_somebody_waits_for_goes_first(self) -> None:
        good.enqueue()
        urgent.enqueue()

        worker.new_worker().run()

        self.assertEqual(ran, ["urgent", "good"])

    def test_a_task_cut_off_by_a_restart_has_failed_and_is_not_run_again(self) -> None:
        result = good.enqueue()
        DBTaskResult.objects.update(status=TaskResultStatus.RUNNING)

        with self.assertLogs("tasks.worker", "WARNING"):
            worker.fail_interrupted()
        worker.new_worker().run()

        result.refresh()
        self.assertEqual(result.status, TaskResultStatus.FAILED)
        self.assertEqual(ran, [])

    def test_the_loop_goes_on_after_a_failed_round(self) -> None:
        ScheduledTask.objects.filter(name="bad").update(enabled=False)
        with (
            patch("django_tasks_db.management.commands.db_worker.Worker.configure_signals"),
            patch("tasks.worker.look_at_schedules", side_effect=IntegrityError("locked")) as look,
            patch("tasks.worker.time.sleep", side_effect=[None, KeyboardInterrupt]),
            self.assertLogs("tasks.worker", "ERROR"),
            self.assertRaises(KeyboardInterrupt),
        ):
            good.enqueue()
            worker.run_forever()

        self.assertEqual(look.call_count, 1)  # the schedules only every 30 seconds
        self.assertEqual(ran, ["good"])  # the queue every second

    def test_the_command_runs_one_round(self) -> None:
        ScheduledTask.objects.filter(name="bad").update(enabled=False)
        out = StringIO()

        call_command("run_worker", "--once", stdout=out)

        self.assertEqual(out.getvalue().strip(), "Due: good.")
        self.assertEqual(ran, ["good"])


class AdminTests(TasksCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.list_url = reverse("admin:tasks_scheduledtask_changelist")

    def test_the_list_shows_each_task_and_whether_the_worker_runs(self) -> None:
        self.assertContains(self.client.get(self.list_url), "The worker has never run")
        self.run_once()

        page = self.client.get(self.list_url)
        for text in ("A good one", "The bad one", "daily at 03:00", "every 5 min", ">OK<", ">Failed<"):
            self.assertContains(page, text)
        for text in ("Always works", "Deleted 3 things.", "no such calendar"):
            self.assertNotContains(page, text)  # on the task's own page
        self.assertNotContains(page, "The worker")

        Heartbeat.objects.update(seen_at=timezone.now() - timedelta(hours=2))
        self.assertContains(self.client.get(self.list_url), "The worker was last seen at")

    def test_queue_now_enqueues_also_when_it_is_off(self) -> None:
        Heartbeat.objects.create(seen_at=timezone.now())
        ScheduledTask.objects.update(enabled=False)
        data = {"action": "queue_now", "_selected_action": [self.row("good").pk]}

        self.assertContains(self.client.post(self.list_url, data, follow=True), "Queued: A good one.")
        self.assertContains(
            self.client.post(self.list_url, data, follow=True), "Already waiting or running: A good one."
        )
        self.assertEqual(ran, [])
        worker.new_worker().run()
        self.assertEqual(ran, ["good"])

    def test_a_tasks_page_names_it_and_its_queue_action(self) -> None:
        self.run_once()
        row = self.row("bad")
        url = reverse("admin:tasks_scheduledtask_change", args=[row.pk])

        page = self.client.get(url)

        for text in ("Queue “The bad one”", "Always fails", "ValueError: no such calendar"):
            self.assertContains(page, text)
        run = reverse("admin:django_tasks_database_dbtaskresult_change", args=[row.last_result_id])
        self.assertContains(page, f'href="{run}"')

        data = {"CHANGE_FORM-action": "queue_now", "_selected_action": [row.pk]}
        said = self.client.post(url, data, follow=True)
        self.assertContains(said, "Queued: The bad one.")

    def test_queueing_says_when_the_worker_is_stopped(self) -> None:
        data = {"action": "queue_now", "_selected_action": [self.row("good").pk]}

        page = self.client.post(self.list_url, data, follow=True)

        self.assertContains(page, "Queued: A good one. It waits: the worker is stopped or busy.")

    def test_a_task_gone_from_the_code_is_refused(self) -> None:
        row = ScheduledTask.objects.create(name="gone", every_minutes=1)
        data = {"action": "queue_now", "_selected_action": [row.pk]}

        self.assertContains(self.client.post(self.list_url, data, follow=True), "No longer in the code: Gone.")
        self.assertFalse(scheduling.enqueue(row))
        self.assertEqual(DBTaskResult.objects.count(), 0)

    def test_failed_schedules_come_first_then_by_title(self) -> None:
        url = self.list_url
        titles = [row.name for row in self.client.get(url).context["cl"].result_list]
        self.assertEqual(titles, ["good", "bad"])  # "A good one", "The bad one"

        self.run_once()

        self.assertEqual([row.name for row in self.client.get(url).context["cl"].result_list], ["bad", "good"])

    def test_the_next_run_says_what_it_waits_for(self) -> None:
        Heartbeat.objects.create(seen_at=timezone.now())
        self.assertContains(self.client.get(self.list_url), "within a minute")
        an_hour_ago = timezone.now() - timedelta(hours=1)
        ScheduledTask.objects.filter(name="bad").update(last_enqueued_at=an_hour_ago)
        self.assertContains(self.client.get(self.list_url), "overdue since")

        scheduling.enqueue(self.row("good"))
        DBTaskResult.objects.update(enqueued_at=timezone.now() - timedelta(minutes=12))
        self.assertContains(self.client.get(self.list_url), "waiting for 12 min")
        self.assertContains(self.client.get(reverse("admin:index")), "1 waiting (oldest for 12 min)")

        DBTaskResult.objects.update(status=TaskResultStatus.RUNNING, started_at=timezone.now())
        self.assertContains(self.client.get(self.list_url), "running")
        Heartbeat.objects.update(seen_at=timezone.now() - timedelta(hours=2))
        self.assertContains(self.client.get(self.list_url), "is marked as running")

    def test_the_overview_links_a_problem_to_its_runs(self) -> None:
        runs = reverse("admin:django_tasks_database_dbtaskresult_changelist")
        index = reverse("admin:index")
        self.assertContains(self.client.get(index), f'href="{runs}?status__exact=READY"')  # never run
        self.assertNotContains(self.client.get(index), "status__exact=FAILED")

        self.run_once()

        page = self.client.get(index)
        self.assertContains(page, f'href="{runs}?status__exact=FAILED"')
        self.assertNotContains(page, "status__exact=READY")

    def test_the_schedule_is_changed_in_the_form_and_checked(self) -> None:
        url = reverse("admin:tasks_scheduledtask_change", args=[self.row("good").pk])

        both = self.client.post(url, {"enabled": "on", "every_minutes": "10", "daily_at": "04:30"})
        self.assertContains(both, "Set either")
        self.client.post(url, {"enabled": "on", "every_minutes": "", "daily_at": "04:30"})

        self.assertEqual(self.row("good").daily_at, time(4, 30))

    def test_tasks_are_neither_added_nor_deleted(self) -> None:
        self.assertEqual(self.client.get(reverse("admin:tasks_scheduledtask_add")).status_code, 403)
        delete = reverse("admin:tasks_scheduledtask_delete", args=[self.row("good").pk])
        self.assertEqual(self.client.post(delete, {"post": "yes"}).status_code, 403)

    def test_runs_are_listed_with_how_they_went(self) -> None:
        self.run_once()
        url = reverse("admin:django_tasks_database_dbtaskresult_changelist")

        page = self.client.get(url)
        self.assertContains(page, "Deleted 3 things.")
        self.assertContains(page, "no such calendar")
        self.assertNotContains(self.client.get(url, {"status__exact": "FAILED"}), "Deleted 3 things.")

        failed = DBTaskResult.objects.failed().get()
        detail = self.client.get(reverse("admin:django_tasks_database_dbtaskresult_change", args=[failed.pk]))
        self.assertContains(detail, "Traceback")
        schedule = reverse("admin:tasks_scheduledtask_change", args=[self.row("bad").pk])
        self.assertContains(detail, f'<a href="{schedule}">The bad one</a>')
        self.assertContains(detail, f"<title>The bad one, {when(failed.enqueued_at, year=True)} |")
        self.assertContains(self.client.get(reverse("admin:index")), "1 failed")


class SchedulePreviewTests(TasksCase):
    """A refused schedule form draws its page; what was typed is on the row then."""

    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        ScheduledTask.objects.update(last_enqueued_at=timezone.now())
        self.url = reverse("admin:tasks_scheduledtask_change", args=[self.row("good").pk])

    def test_a_schedule_that_cant_be_saved_has_no_next_run(self) -> None:
        for minutes, daily in (("", ""), ("10", "04:30"), ("0", ""), ("", "nonsense")):
            with self.subTest(minutes=minutes, daily=daily):
                page = self.client.post(self.url, {"enabled": "on", "every_minutes": minutes, "daily_at": daily})

                self.assertEqual(page.status_code, 200)
                self.assertEqual((self.row("good").every_minutes, self.row("good").daily_at), (None, time(3)))

    def test_either_alone_is_saved(self) -> None:
        for minutes, daily in (("10", ""), ("", "04:30")):
            with self.subTest(minutes=minutes, daily=daily):
                data = {"enabled": "on", "every_minutes": minutes, "daily_at": daily}

                self.assertEqual(self.client.post(self.url, data).status_code, 302)


class StaleRunTests(TasksCase):
    def test_what_summary_and_list_say_of_old_missing_and_waiting_runs(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        scheduling.enqueue(self.row("good"))
        DBTaskResult.objects.update(enqueued_at=timezone.now() - timedelta(days=10))
        ScheduledTask.objects.filter(name="bad").update(last_result_id="not-a-uuid")

        self.assertContains(self.client.get(reverse("admin:index")), "1 kept, 1 waiting")
        rows = self.client.get(reverse("admin:tasks_scheduledtask_changelist"))
        self.assertContains(rows, "waiting for 10 days")
        DBTaskResult.objects.all().delete()
        rows = self.client.get(reverse("admin:tasks_scheduledtask_changelist"))
        self.assertNotContains(rows, "waiting for")


class TwoConnectionTests(TransactionTestCase):
    """An old copy of a row, after another connection has enqueued it."""

    def setUp(self) -> None:
        ran.clear()
        patcher = patch("tasks.scheduling.schedules", return_value=SCHEDULES)
        patcher.start()
        self.addCleanup(patcher.stop)
        scheduling.register()

    def elsewhere(self, name: str) -> None:
        def run() -> None:
            try:
                scheduling.enqueue(ScheduledTask.objects.get(name=name))
            finally:
                connection.close()

        thread = threading.Thread(target=run)
        thread.start()
        thread.join()

    def test_a_task_enqueued_elsewhere_is_not_enqueued_again(self) -> None:
        stale = ScheduledTask.objects.get(name="good")
        self.elsewhere("good")

        self.assertFalse(scheduling.enqueue(stale))

        self.assertEqual(DBTaskResult.objects.count(), 1)

    def test_one_run_and_finished_meanwhile_is_no_longer_due(self) -> None:
        stale = ScheduledTask.objects.get(name="good")
        now = timezone.now()
        self.assertTrue(stale.is_due(now))
        self.elsewhere("good")
        worker.new_worker().run()

        self.assertFalse(scheduling.enqueue(stale, due_at=now))

        self.assertEqual((DBTaskResult.objects.count(), ran), (1, ["good"]))
