"""Phone widths, and what a screen reader or a keyboard meets."""

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from training.services.sessions import finish_session, log_set, start_session
from training.tests.factories import WORK_6_8, make_exercise, make_program, make_workout
from webapp.harness import BrowserTestCase, browser_test

# fields, buttons and column names that stick out of their card, or a column name broken over two lines
CLIPPED = """() => [...document.querySelectorAll('.training-set-row')].filter(r => r.offsetParent).flatMap(row => {
  const box = row.closest('.training-card').getBoundingClientRect();
  const out = row.scrollWidth > row.clientWidth + 1 ? ['row scrolls'] : [];
  for (const el of row.children) {
    const r = el.getBoundingClientRect();
    if (r.right > box.right + 1 || r.right > innerWidth) out.push('outside: ' + el.outerHTML.slice(0, 60));
    if (el.tagName === 'SPAN' && el.scrollWidth > el.clientWidth + 1) out.push('broken: ' + el.textContent);
  }
  return out;
})"""
TAB_TOPS = "[...document.querySelectorAll('.header-tabbed .nav-item')].map(e => e.getBoundingClientRect().top)"


@browser_test
class TestNarrowPhones(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        program = make_program(user=self.user)
        self.workout = make_workout(program, "Upper A", [(make_exercise("Bench press"), [WORK_6_8] * 2)])
        self.set_viewport("mobile")

    def open(self, name: str, *args: int) -> None:
        self.page.goto(self.url(reverse(f"training:{name}", args=args)))
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")

    def assert_fits_the_screen(self) -> None:
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)

    def test_the_editor_at_every_phone_width(self) -> None:
        for width, enlarged in ((320, False), (360, False), (390, False), (320, True)):
            with self.subTest(width=width, enlarged=enlarged):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.open("workout", self.workout.pk)
                if enlarged:
                    self.page.add_style_tag(
                        content=".training { --fs-xs: 20px; } .training .form-control { font-size: 26px }"
                    )
                self.page.get_by_role("button", name="edit", exact=True).click()
                self.page.get_by_label("Set 1 most reps").fill("999")

                self.assertEqual(self.page.evaluate(CLIPPED), [])
                self.assert_fits_the_screen()
                save = self.page.get_by_role("button", name="save", exact=True).bounding_box()
                cancel = self.page.get_by_role("button", name="cancel", exact=True).bounding_box()
                assert save is not None and cancel is not None
                self.assertLess(abs(save["y"] - cancel["y"]), 4)
                self.assertEqual(len(set(self.page.evaluate(TAB_TOPS))), 1)
        self.assert_accessible()

    def test_the_muscle_summary_stays_open_through_a_save(self) -> None:
        self.open("workout", self.workout.pk)
        toggle = self.page.locator(".training-muscles-toggle")
        muscles = self.page.locator(".training-involvement")
        expect(muscles).to_be_hidden()
        toggle.click()
        expect(muscles).to_be_visible()

        self.page.get_by_role("button", name="edit", exact=True).click()
        self.page.locator(".training-card").get_by_role("button", name="+ set").click()
        with self.page.expect_response("**/muscles/"):
            self.page.get_by_role("button", name="save", exact=True).click()

        expect(muscles).to_be_visible()
        expect(toggle).to_have_attribute("aria-expanded", "true")

    def test_pages_with_history_are_accessible(self) -> None:
        then = timezone.now() - timedelta(days=8)
        session = start_session(self.user, self.workout, now=then)
        for session_set in session.exercises.get().sets.all():
            log_set(session_set, 8, None, now=then)
        finish_session(session, now=then + timedelta(hours=1))
        open_session = start_session(self.user, self.workout)

        self.open("session", open_session.pk)
        expect(self.page.get_by_role("group", name="Bench press")).to_be_visible()
        self.assert_accessible()
        for page in ("muscles", "stats", "measurements_new"):
            with self.subTest(page):
                self.open(page)
                if page == "stats":
                    self.page.get_by_text("numbers by week").click()
                self.assert_accessible()
                self.assert_fits_the_screen()
        self.open("muscles")
        history = self.page.get_by_role("group", name="Sets per muscle, by week")
        history.focus()
        expect(history).to_be_focused()
