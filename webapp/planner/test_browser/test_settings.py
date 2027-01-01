"""The settings page follows what you type: what a value does, the example of rest, and a warning about history."""

from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import Locator, expect

from planner.models import Setting
from webapp.harness import BrowserTestCase, browser_test


@override_settings(PLANNER_MAX_DAILY_MINUTES=300, PLANNER_MAX_BLOCK_MINUTES=120, PLANNER_REST_MINUTES_PER_HOUR=15)
@browser_test
class TestSettings(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.page.goto(self.url(reverse("planner:settings")))

    def row(self, key: str) -> Locator:
        return self.page.locator(f".setting-row[data-setting='{key}']")

    def test_a_hint_follows_the_value_you_type(self) -> None:
        freeze = self.row("freeze_hours")
        hours, hint = freeze.locator("input[type=number]"), freeze.locator("[data-hint]")
        expect(hint).to_have_text("The planner can reschedule upcoming work at any time.")
        for typed, within in (("2", "2 hours"), ("1", "1 hour")):
            hours.fill(typed)
            expect(hint).to_have_text(
                f"The planner tries to keep blocks starting within the next {within} in place. "
                "Missed blocks and higher-priority work can still change the plan."
            )
        hours.fill("")  # blank is the default, 0
        expect(hint).to_have_text("The planner can reschedule upcoming work at any time.")
        self.assertFalse(Setting.objects.exists())  # nothing is saved yet
        self.assert_accessible()
        self.assert_no_js_errors()

    def test_the_default_is_said_only_beside_another_value(self) -> None:
        longest = self.row("max_block_minutes")
        minutes, unlimited = longest.locator("input[type=number]"), longest.get_by_label("Unlimited")
        default = longest.get_by_text("Default is 120 min", exact=True)
        expect(self.page.locator(".setting-row").first).to_be_visible()
        expect(self.page.get_by_text("Default is").locator("visible=true")).to_have_count(0)
        minutes.fill("140")
        expect(default).to_be_visible()
        for same in ("120", ""):  # blank is the default
            minutes.fill(same)
            expect(default).to_be_hidden()
        unlimited.check()
        expect(default).to_be_visible()
        unlimited.uncheck()
        minutes.fill("140")
        self.page.locator("#settings").get_by_role("button", name="Save changes").click()

        expect(self.page.locator("#messages")).to_contain_text("Maximum block duration changed")
        expect(default).to_be_visible()
        self.assert_no_js_errors()

    def test_unlimited_turns_the_number_off_and_is_saved(self) -> None:
        daily = self.row("max_daily_minutes")
        minutes, unlimited = daily.locator("input[type=number]"), daily.get_by_label("Unlimited")
        hint = daily.locator("[data-hint]")
        expect(minutes).to_be_enabled()
        minutes.fill("0")
        expect(hint).to_have_text(
            "The planner won't schedule draining work automatically. Fixed activities will remain. "
            "You can set a different budget for a single day in Week."
        )
        unlimited.check()
        expect(minutes).to_be_disabled()
        expect(hint).to_contain_text("The maximum time you want to spend on draining activities each day.")
        unlimited.uncheck()
        expect(minutes).to_be_enabled()
        expect(minutes).to_have_value("0")  # what was typed is still there
        unlimited.check()
        self.page.locator("#settings").get_by_role("button", name="Save changes").click()

        expect(self.page.locator("#messages")).to_contain_text("Daily energy budget changed from 300 min to Unlimited")
        expect(unlimited).to_be_checked()
        expect(minutes).to_be_disabled()
        expect(daily.get_by_text("Default is 300 min", exact=True)).to_be_visible()
        self.assert_no_js_errors()

    def test_the_example_of_rest_follows_both_settings(self) -> None:
        self.page.locator(".energy-example summary").click()
        hour = self.page.locator(".energy-example tr[data-minutes='60'] [data-rest]")
        rests = self.page.locator(".energy-example [data-rest]")
        expect(hour).to_have_text("15 min")
        self.row("rest_minutes_per_hour").locator("input[type=number]").fill("30")
        expect(hour).to_have_text("30 min")
        expect(rests.last).to_have_text("30 min")  # never more than the maximum
        longest = self.row("max_rest_minutes")
        longest.locator("input[type=number]").fill("75")
        expect(rests.last).to_have_text("1 h 15 min")
        expect(hour).to_have_text("30 min")
        expect(longest.locator("[data-hint]")).to_have_text(
            "Rest never lasts longer than 75 minutes, even after a long activity."
        )
        self.row("rest_minutes_per_hour").locator("input[type=number]").fill("0")
        expect(rests.last).to_have_text("0 min")
        self.assert_no_js_errors()

    def test_the_example_of_energy_follows_the_daily_budget(self) -> None:
        self.page.locator(".energy-example summary").click()
        longest = self.page.locator(".energy-example tr[data-minutes='180'] td").nth(1)
        daily = self.row("max_daily_minutes")
        minutes, unlimited = daily.locator("input[type=number]"), daily.get_by_label("Unlimited")
        expect(longest).to_have_text("3 h / 5 h")
        for typed, said in (
            ("150", "3 h / 2 h 30 min · 30 min over"),
            ("0", "3 h / 0 h · 3 h over"),
            ("", "3 h / 5 h"),
        ):
            minutes.fill(typed)
            expect(longest).to_have_text(said)
        unlimited.check()
        expect(longest).to_have_text("3 h · Unlimited")
        unlimited.uncheck()
        minutes.fill("150")
        self.page.locator("#settings").get_by_role("button", name="Save changes").click()

        expect(self.page.locator("#messages")).to_contain_text("Daily energy budget changed")
        with_script = longest.text_content()
        self.page.route("**/settings*.js", lambda route: route.abort())
        self.page.reload()
        self.assertEqual(longest.text_content(), with_script)  # the server says the same as the script

    def test_a_shorter_history_warns_before_it_is_saved(self) -> None:
        history, warning = self.row("history_days"), self.page.locator("#history-warning")
        days = history.locator("input[type=number]")
        expect(warning).to_be_hidden()
        days.fill("7")
        expect(warning).to_have_text(
            "Older history will be deleted during the next daily cleanup. "
            "Deleted history cannot be restored through Undo."
        )
        expect(warning).to_be_visible()
        self.assert_accessible()
        days.fill("60")
        expect(warning).to_be_hidden()
        days.fill("7")
        history.get_by_label("Keep indefinitely").check()
        expect(warning).to_be_hidden()
        expect(days).to_be_disabled()
        self.assert_no_js_errors()
