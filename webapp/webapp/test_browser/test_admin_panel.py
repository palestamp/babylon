from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.urls import reverse

from planner.services.google_sync import SyncResult
from tasks import scheduling
from tasks.models import ScheduledTask
from webapp.admin_panel.site import SECTIONS
from webapp.harness import BrowserTestCase, browser_test, run_tasks

PAGES = [
    reverse("admin:index"),
    *(reverse(f"admin:{label.lower().replace('.', '_')}_changelist") for label in SECTIONS),
    reverse("admin:auth_user_add"),
    reverse("admin:library_apitoken_add"),
    reverse("admin:oauth2_provider_application_add"),
]


@browser_test
class TestAdminPanel(BrowserTestCase):
    def test_add_a_person_with_a_role(self) -> None:
        # A live-server test case empties the database between tests, which removes the roles the
        # migrations made once another browser test has run first: bring one's own.
        Group.objects.create(name="Panel test role")
        self.page.goto(self.url(reverse("home")))
        self.page.click("text=admin")
        self.page.click(".panel-tabs >> text=people")
        self.page.click("text=Add person")
        self.page.fill("#id_username", "ann")
        self.page.fill("#id_password1", "correct horse battery")
        self.page.fill("#id_password2", "correct horse battery")
        self.page.check("label:has-text('Panel test role') input")
        self.page.click("input[name=_save]")
        self.page.wait_for_selector(".messagelist")

        self.assertEqual([group.name for group in User.objects.get(username="ann").groups.all()], ["Panel test role"])
        self.assert_no_js_errors()

    def test_a_card_opens_its_section_and_its_problem_link_what_is_wrong(self) -> None:
        self.page.goto(self.url(reverse("admin:index")))
        self.page.click(".panel-card:has-text('schedules')", position={"x": 5, "y": 5})  # anywhere on the card
        self.page.wait_for_url("**/tasks/scheduledtask/")

        self.page.goto(self.url(reverse("admin:index")))
        self.page.click(".panel-card:has-text('schedules') em a")  # the worker never ran here
        self.page.wait_for_url("**status__exact=READY")

    def test_no_page_is_wider_than_a_phone(self) -> None:
        scheduling.register()
        row = ScheduledTask.objects.get(name="sync_google_calendar")
        scheduling.enqueue(row)
        failed = SyncResult(error="calendar not shared")  # its page has a traceback
        with (
            patch("planner.services.google_sync.sync_all", return_value=[failed]),
            self.assertLogs("django.tasks", "ERROR"),
        ):
            run_tasks()
        detail = [
            reverse("admin:tasks_scheduledtask_change", args=[row.pk]),
            reverse("admin:django_tasks_database_dbtaskresult_change", args=[row.last_result_id]),
        ]
        self.set_viewport("mobile")
        for path in [*PAGES, *detail, reverse("admin:auth_user_change", args=[self.user.pk])]:
            with self.subTest(path=path):
                self.page.goto(self.url(path))
                wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                self.assertLessEqual(self.page.evaluate(wide), 0)
        self.page.goto(self.url(detail[1]))
        spills = "pre => pre.getBoundingClientRect().right > pre.closest('fieldset').getBoundingClientRect().right"
        self.assertFalse(self.page.locator(".readonly pre").evaluate(spills))  # it scrolls inside its box
