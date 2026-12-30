from django.urls import reverse
from playwright.sync_api import expect

from training.models import SessionSet
from training.services.sessions import add_set, remove_set, start_session
from training.tests.factories import WORK_6_8, make_exercise, make_program, make_workout
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestStaleSession(BrowserTestCase):
    def test_a_double_tap_adds_one_set_and_a_set_gone_elsewhere_is_said(self) -> None:
        program = make_program(user=self.user)
        workout = make_workout(program, "Upper A", [(make_exercise("Bench press"), [WORK_6_8])])
        session = start_session(self.user, workout)
        item = session.exercises.get()
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:session", args=[session.pk])))

        self.page.get_by_role("button", name="Actions for Bench press").click()
        self.page.get_by_role("button", name="+ set").dblclick()
        expect(self.page.locator(".training-set")).to_have_count(2)

        extra = SessionSet.objects.get(session_exercise=item, position=2)
        remove_set(extra)
        add_set(item)  # another set now: the page's second row is gone
        self.page.get_by_label("Set 2 reps", exact=True).fill("8")
        self.page.get_by_role("button", name="Log set 2").click()

        expect(self.page.get_by_text("That set has been removed.")).to_be_visible()
        expect(self.page.locator(".training-set")).to_have_count(2)
        self.assertFalse(SessionSet.objects.filter(done_at__isnull=False).exists())
        self.assert_no_js_errors()


@browser_test
class TestEndingSession(BrowserTestCase):
    def test_nothing_done_offers_to_discard_and_an_undo_says_what_is_next(self) -> None:
        program = make_program(user=self.user)
        workout = make_workout(program, "Upper A", [(make_exercise("Bench press"), [WORK_6_8])])
        make_workout(program, "Lower A", [(make_exercise("Squat"), [WORK_6_8])])
        session = start_session(self.user, workout)
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:session", args=[session.pk])))
        self.accept_dialogs()

        self.page.get_by_role("button", name="finish session").click()
        expect(self.page.get_by_role("button", name="skip Upper A, next is Lower A")).to_be_visible()
        self.assert_accessible()
        self.page.get_by_role("link", name="back to the session").click()
        self.page.wait_for_function("() => window.Alpine && window.htmx && !document.querySelector('[x-cloak]')")
        self.page.get_by_label("Set 1 weight").fill("60")
        self.page.get_by_label("Set 1 reps", exact=True).fill("8")
        self.page.get_by_role("button", name="Log set 1").click()
        expect(self.page.get_by_role("button", name="undo")).to_be_visible()
        self.page.get_by_role("button", name="finish session").click()
        expect(self.page.locator("#session-summary")).to_contain_text("1 of 1 sets done")

        self.page.get_by_role("button", name="undo").click()
        expect(self.page.locator("#session-summary")).to_contain_text("so Lower A is next")
        self.page.get_by_role("button", name="discard empty session").click()
        expect(self.page.get_by_role("heading", name="Today")).to_be_visible()
        self.assert_no_js_errors()
