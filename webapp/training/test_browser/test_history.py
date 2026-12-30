from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from training.services.sessions import start_session
from training.tests.factories import WORK_6_8, make_exercise, make_program, make_workout, train
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestHistory(BrowserTestCase):
    def test_history_opens_in_a_card_and_as_a_page(self) -> None:
        bench = make_exercise("Bench press")
        workout = make_workout(make_program(user=self.user), "A", [(bench, [WORK_6_8])])
        train(workout, timezone.now() - timedelta(days=3), {bench: [(8, "72.5")]})
        session = start_session(self.user, workout)
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:session", args=[session.pk])))
        self.wait_for_scripts()
        typed = self.page.locator("[name=weight]").first
        typed.fill("75")

        self.page.get_by_label("History of Bench press").click()

        expect(self.page.locator(".training-visit")).to_contain_text("72.5 kg × 8")
        expect(typed).to_have_value("75")
        self.assert_accessible()

        self.page.goto(self.url(reverse("training:sessions")))
        self.page.locator("select[name=exercise]").select_option(str(bench.pk))
        self.page.get_by_role("button", name="show").click()
        self.page.get_by_role("link", name="Bench press, set by set").click()
        expect(self.page.locator("h1")).to_have_text("Bench press")
        overflow = "document.documentElement.scrollWidth - window.innerWidth"
        self.assertLessEqual(self.page.evaluate(overflow), 0)
        self.assert_accessible()
