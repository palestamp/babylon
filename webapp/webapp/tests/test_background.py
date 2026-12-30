from datetime import time
from unittest.mock import patch

from django.tasks import TaskResultStatus
from django.test import TestCase, override_settings

from planner.services.google_sync import SyncResult
from webapp.background import Schedule, schedules
from webapp.harness import run_tasks


class SchedulesTests(TestCase):
    def test_every_app_s_schedules_are_found(self) -> None:
        self.assertEqual(
            {name: (s.every_minutes, s.daily_at) for name, s in schedules().items()},
            {
                "clear_sessions": (None, time(3)),
                "prune_results": (None, time(3)),
                "purge_meal_photos": (None, time(3)),
                "purge_planner": (None, time(3)),
                "purge_task_progress": (None, time(3)),
                "sync_google_calendar": (5, None),
            },
        )

    def test_each_task_runs_and_says_what_it_did(self) -> None:
        results = {name: schedule.task.enqueue() for name, schedule in schedules().items()}
        run_tasks()

        for name, result in results.items():
            with self.subTest(name=name):
                result.refresh()
                self.assertTrue(result.return_value)

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/key.json", GOOGLE_CALENDAR_ID="me@example.com")
    def test_a_failed_google_sync_is_a_failed_task(self) -> None:
        result = schedules()["sync_google_calendar"].task.enqueue()
        failed = SyncResult(error="calendar not shared")
        with (
            patch("planner.services.google_sync.sync", return_value=failed),
            self.assertLogs("django.tasks", "ERROR"),
        ):
            run_tasks()

        result.refresh()
        self.assertEqual(result.status, TaskResultStatus.FAILED)
        self.assertIn("calendar not shared", result.errors[0].traceback)

    def test_a_google_sync_says_what_failed_first(self) -> None:
        worked, failed = SyncResult(updated=2), SyncResult(error="calendar not shared")
        result = schedules()["sync_google_calendar"].task.enqueue()
        with (
            patch("planner.services.google_sync.sync_all", return_value=[worked, failed]),
            self.assertLogs("django.tasks", "ERROR"),
        ):
            run_tasks()

        result.refresh()
        self.assertIn(f"GoogleError: {failed} {worked}", result.errors[0].traceback)

    def test_a_schedule_has_exactly_one_time(self) -> None:
        task = schedules()["purge_planner"].task
        for every, daily in ((None, None), (5, time(3))):
            with self.subTest(every=every), self.assertRaises(ValueError):
                Schedule(task, "x", title="X", every_minutes=every, daily_at=daily)
