from django.urls import reverse
from playwright.sync_api import expect

from library.browser import BrowserTestCase, browser_test
from planner.models import Series, Step


@browser_test
class TestPlanner(BrowserTestCase):
    def test_form_shows_the_fields_of_the_chosen_kind(self) -> None:
        self.page.goto(self.url(reverse("planner:series_new")))

        expect(self.page.locator("#id_start")).to_be_visible()
        expect(self.page.locator("#id_rrule")).to_be_hidden()
        self.page.select_option("#id_kind", "recurring")
        expect(self.page.locator("#id_rrule")).to_be_visible()
        self.page.select_option("#id_kind", "chain")
        expect(self.page.locator("#id_start")).to_be_hidden()
        expect(self.page.locator("#id_window_start")).to_be_visible()
        self.assert_no_js_errors()

    def test_build_a_chain_and_work_through_it(self) -> None:
        self.page.goto(self.url(reverse("planner:agenda")))
        self.page.click("text=new series")
        self.page.fill("#id_title", "Driving theory")
        self.page.select_option("#id_kind", "chain")
        self.page.click("button:has-text('create')")

        expect(self.page.locator("h3")).to_have_text("Driving theory")
        for title in ("Signs", "Priority rules"):
            self.page.fill("input[name=title]", title)
            self.page.click("button:has-text('add step')")
        expect(self.page.locator(".planner-step")).to_have_count(2)
        self.assertEqual(Step.objects.filter(series__title="Driving theory", start__isnull=False).count(), 2)

        self.page.locator(".planner-step").first.get_by_role("button", name="done").click()
        expect(self.page.locator(".planner-step.suppressed")).to_have_count(1)
        expect(self.page.locator(".planner-step").first.get_by_role("button", name="reopen")).to_be_visible()

        self.accept_dialogs()
        self.page.locator(".planner-step").last.get_by_role("button", name="delete").click()
        expect(self.page.locator(".planner-step")).to_have_count(1)
        self.assert_no_js_errors()

    def test_delete_series_returns_to_the_agenda(self) -> None:
        series = Series.objects.create(
            title="Gym", kind=Series.Kind.SINGLE, start="2099-01-01T10:00Z", duration_minutes=60
        )
        self.page.goto(self.url(reverse("planner:series_detail", args=[series.pk])))

        self.accept_dialogs()
        self.page.click("button:has-text('delete')")

        self.page.wait_for_url(self.url(reverse("planner:agenda")))
        self.assertFalse(Series.objects.exists())
