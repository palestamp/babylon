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
