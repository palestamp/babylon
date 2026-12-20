from datetime import time
from unittest.mock import patch

from django.tasks import TaskResultStatus
from django.test import TestCase, override_settings

from planner.services.google_sync import SyncResult
from webapp.scheduled_tasks import ScheduledTask, scheduled_tasks


class ScheduledTasksTests(TestCase):
    def test_every_app_s_tasks_are_found(self) -> None:
        schedules = {name: (s.every_minutes, s.daily_at) for name, s in scheduled_tasks().items()}

        self.assertEqual(
            schedules,
            {
                "clear_sessions": (None, time(3)),
                "purge_jobs": (None, time(3)),
                "purge_planner": (None, time(3)),
                "sync_google_calendar": (5, None),
            },
        )

    def test_each_task_runs_and_says_what_it_did(self) -> None:
        for name, scheduled in scheduled_tasks().items():
            with self.subTest(name=name):
                self.assertTrue(scheduled.task.enqueue().return_value)

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/key.json", GOOGLE_CALENDAR_ID="me@example.com")
    def test_a_failed_google_sync_is_a_failed_task(self) -> None:
        failed = SyncResult(error="calendar not shared")
        with (
            patch("planner.services.google_sync.sync", return_value=failed),
            self.assertLogs("django.tasks", "ERROR"),
        ):
            result = scheduled_tasks()["sync_google_calendar"].task.enqueue()

        self.assertEqual(result.status, TaskResultStatus.FAILED)
        self.assertIn("calendar not shared", result.errors[0].traceback)

    def test_a_task_needs_exactly_one_schedule(self) -> None:
        task = scheduled_tasks()["purge_jobs"].task
        for every, daily in ((None, None), (5, time(3))):
            with self.subTest(every=every), self.assertRaises(ValueError):
                ScheduledTask(task, "x", every_minutes=every, daily_at=daily)
