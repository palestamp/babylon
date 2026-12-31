"""The rest timer on a small phone: it survives a reload and a locked screen, and covers nothing."""

from datetime import datetime, timedelta

from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect

from training.models import Exercise, SetType
from training.services.planning import SetRow, add_planned_exercise, add_workout, create_program, save_planned_sets
from training.services.sessions import start_session
from webapp.harness import BrowserTestCase, browser_test


@browser_test
@override_settings(FEEDBACK_GITHUB_TOKEN="token")
class TestRest(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        workout = add_workout(create_program(self.user, "Upper"), "A")
        for name, load in (("Bankdrücken with dumbbells", "per_hand"), ("Assisted pull-up", "assistance")):
            kind = "bodyweight" if load == "assistance" else "weighted"
            exercise = Exercise.objects.create(name=name, kind=kind, load=load)
            save_planned_sets(add_planned_exercise(workout, exercise), [SetRow(SetType.WORKING, 6, 8)] * 2)
        self.session = start_session(self.user, workout)
        self.page.set_viewport_size({"width": 320, "height": 640})
        self.now = datetime.now()
        # the time stands still, so that a slow runner loses no seconds; the page's timers still run
        self.page.clock.set_fixed_time(self.now)
        self.open()
        self.bar = self.page.locator(".training-rest")
        self.left = self.page.get_by_role("timer")

    def open(self) -> None:
        self.page.goto(self.url(reverse("training:session", args=[self.session.pk])))
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")

    def pass_time(self, seconds: int) -> None:
        """One jump, as on a locked phone, which runs no timers."""
        self.now += timedelta(seconds=seconds)
        self.page.clock.set_fixed_time(self.now)

    def choose(self, label: str) -> None:
        with self.page.expect_response(lambda response: response.url.endswith("/training/rest/")):
            self.page.get_by_label("rest timer after each set").select_option(label=label)

    def log(self, card: int, number: int, weight: str = "20") -> None:
        row = self.page.locator("li.training-card").nth(card).locator("li.training-set").nth(number - 1)
        row.locator("input[name=weight]").fill(weight)
        row.locator("input[name=reps]").fill("8")
        row.get_by_role("button", name=f"Log set {number}").click()
        expect(row).to_contain_text("× 8")

    def test_it_runs_from_a_logged_set_through_a_reload_and_a_locked_phone(self) -> None:
        self.log(0, 1)
        expect(self.bar).to_be_hidden()  # off until chosen

        self.choose("1:30")
        self.log(0, 2)
        expect(self.bar).to_be_visible()
        expect(self.bar).to_contain_text("after Bankdrücken with dumbbells, set 2")
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
        for button in self.bar.get_by_role("button").all():
            box = button.bounding_box()
            assert box is not None
            self.assertGreaterEqual(min(box["width"], box["height"]), 44)
        bar, feedback = self.bar.bounding_box(), self.page.locator(".feedback-toggle").bounding_box()
        assert bar is not None and feedback is not None
        self.assertLessEqual(feedback["y"] + feedback["height"], bar["y"])
        self.assert_accessible()
        self.snap("rest-timer")

        self.pass_time(30)
        expect(self.left).to_have_text("1:00")
        self.open()
        expect(self.left).to_have_text("1:00")
        self.page.get_by_role("button", name="15 seconds more").click()
        expect(self.left).to_have_text("1:15")
        self.page.get_by_role("button", name="15 seconds less").click()
        expect(self.left).to_have_text("1:00")

        self.pass_time(120)
        expect(self.bar.get_by_role("status")).to_have_text("rest over")
        expect(self.left).to_have_text("0:00")
        self.page.get_by_role("button", name="Dismiss the rest timer").click()
        expect(self.bar).to_be_hidden()
        self.open()
        expect(self.bar).to_be_hidden()
        self.assert_no_js_errors()

    def test_another_exercise_restarts_it_a_correction_does_not_and_undo_stops_it(self) -> None:
        self.choose("1:00")
        self.log(0, 1)
        self.pass_time(20)
        expect(self.left).to_have_text("0:40")

        first = self.page.locator("li.training-card").nth(0).locator("li.training-set").nth(0)
        first.get_by_role("button", name="edit").click()
        first.locator("input[name=weight]").fill("22.5")
        first.get_by_role("button", name="Log set 1").click()
        expect(first).to_contain_text("22.5 kg per hand × 8")
        expect(self.left).to_have_text("0:40")

        self.log(1, 1)
        expect(self.left).to_have_text("1:00")
        expect(self.bar).to_contain_text("after Assisted pull-up, set 1")
        second = self.page.locator("li.training-card").nth(1).locator("li.training-set").nth(0)
        expect(second).to_contain_text("20 kg assistance × 8")

        self.accept_dialogs()
        second.get_by_role("button", name="undo").click()
        expect(self.bar).to_be_hidden()

        self.log(1, 2)
        expect(self.bar).to_be_visible()
        self.choose("off")
        expect(self.bar).to_be_hidden()
