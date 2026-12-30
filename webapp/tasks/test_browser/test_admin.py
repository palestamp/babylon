from unittest.mock import patch

from django.core.management import CommandError
from django.urls import reverse

from tasks import scheduling
from tasks.models import ScheduledTask
from webapp.harness import BrowserTestCase, browser_test, run_tasks


@browser_test
class WorkerPagesTests(BrowserTestCase):
    def test_a_card_opens_its_section_and_its_problem_link_what_is_wrong(self) -> None:
        self.page.goto(self.url(reverse("admin:index")))
        self.page.click(".panel-card:has-text('schedules')", position={"x": 5, "y": 5})  # anywhere on the card
        self.page.wait_for_url("**/tasks/scheduledtask/")

        self.page.goto(self.url(reverse("admin:index")))
        self.page.click(".panel-card:has-text('schedules') em a")  # the worker never ran here
        self.page.wait_for_url("**status__exact=READY")

    def test_a_failed_run_s_pages_fit_a_phone(self) -> None:
        scheduling.register()
        row = ScheduledTask.objects.get(name="clear_sessions")
        scheduling.enqueue(row)
        with (
            patch("tasks.tasks.call_command", side_effect=CommandError("no sessions")),
            self.assertLogs("django.tasks", "ERROR"),
        ):
            run_tasks()
        run = reverse("admin:django_tasks_database_dbtaskresult_change", args=[row.last_result_id])
        pages = [
            reverse("admin:tasks_scheduledtask_changelist"),
            reverse("admin:tasks_scheduledtask_change", args=[row.pk]),
            reverse("admin:django_tasks_database_dbtaskresult_changelist"),
            run,
        ]

        self.set_viewport("mobile")
        for path in pages:
            with self.subTest(path=path):
                self.page.goto(self.url(path))
                wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                self.assertLessEqual(self.page.evaluate(wide), 0)

        self.page.goto(self.url(run))
        spills = "pre => pre.getBoundingClientRect().right > pre.closest('fieldset').getBoundingClientRect().right"
        self.assertFalse(self.page.locator(".readonly pre").evaluate(spills))  # a traceback scrolls inside its box
