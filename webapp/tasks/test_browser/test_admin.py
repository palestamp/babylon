from unittest.mock import patch

from django.core.management import CommandError
from django.urls import reverse
from playwright.sync_api import expect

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

    def test_a_narrow_screen_shows_a_schedule_s_state_times_and_tick_box(self) -> None:
        scheduling.register()
        scheduling.enqueue(ScheduledTask.objects.get(name="clear_sessions"))
        run_tasks()
        for width in (320, 390, 768, 1079, 1080):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                for section in ("tasks_scheduledtask", "django_tasks_database_dbtaskresult"):
                    self.page.goto(self.url(reverse(f"admin:{section}_changelist")))
                    wide = "box => box.scrollWidth - box.clientWidth"
                    self.assertLessEqual(self.page.locator(".results").evaluate(wide), 0)
                self.assert_accessible()

                self.page.goto(self.url(reverse("admin:tasks_scheduledtask_changelist")))
                row = self.page.get_by_role("row").filter(has_text="Delete expired logins")
                row.scroll_into_view_if_needed()
                for part in ("status", "last_run", "next", "schedule", "switch"):
                    expect(row.locator(f".field-{part}")).to_be_in_viewport(ratio=1)
                expect(self.page.get_by_role("button", name="Run")).to_be_visible()

                tick = row.get_by_role("checkbox")
                expect(tick).to_be_in_viewport(ratio=1)
                self.page.locator("#action-toggle").focus()
                order = []
                for _ in range(30):
                    self.page.keyboard.press("Tab")
                    if row.locator(":focus").count():
                        outline = row.locator(":focus").evaluate("element => getComputedStyle(element).outlineStyle")
                        self.assertNotEqual(outline, "none")
                        order.append(row.locator(":focus").evaluate("element => element.tagName"))
                self.assertEqual(order[:3], ["INPUT", "A", "A"])  # tick box, the task, its last run
                tick.focus()
                self.page.keyboard.press("Space")
                expect(tick).to_be_checked()

    def test_queueing_a_task_on_a_phone(self) -> None:
        scheduling.register()
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("admin:tasks_scheduledtask_changelist")))
        self.page.get_by_role("row").filter(has_text="Delete expired logins").get_by_role("checkbox").check()
        self.page.locator(".actions select").select_option("queue_now")
        self.page.get_by_role("button", name="Run").click()

        expect(self.page.locator(".messagelist")).to_contain_text("Queued: Delete expired logins.")
