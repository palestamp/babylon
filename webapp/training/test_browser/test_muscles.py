from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from training.models import SessionSet, SetType
from training.services.planning import (
    SetRow,
    add_planned_exercise,
    add_workout,
    create_program,
    find_or_create_exercise,
    save_planned_sets,
)
from training.services.sessions import log_set, start_session
from webapp.harness import BrowserTestCase, browser_test

READY = "() => window.Alpine && !document.querySelector('[x-cloak]')"


@browser_test
class TestMuscles(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        program = create_program(self.user, "Upper/Lower")
        self.upper = add_workout(program, "Upper A")
        for name in ("Bench press", "Barbell row"):
            planned = add_planned_exercise(self.upper, find_or_create_exercise(name, "weighted"))
            save_planned_sets(planned, [SetRow(SetType.WORKING, 6, 8)] * 2)
        self.set_viewport("mobile")

    def open(self, path: str) -> None:
        self.page.goto(self.url(path))
        self.page.wait_for_function(READY)

    def assert_fits_the_screen(self) -> None:
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)

    def test_the_muscles_page_fits_a_phone(self) -> None:
        session = start_session(self.user, self.upper, now=timezone.now())
        for session_set in SessionSet.objects.filter(session_exercise__session=session):
            log_set(session_set, 8, None, reps_in_reserve=1)

        self.open(reverse("training:muscles"))

        expect(self.page.locator(".training-figure svg")).to_have_count(2)
        expect(self.page.locator("use.training-level-3").first).to_be_visible()  # chest: 2 sets at RIR 1
        expect(self.page.locator(".training-box").first).to_contain_text("Chest")
        self.assert_fits_the_screen()
        self.assert_no_js_errors()

    def test_choosing_the_female_figure_on_a_phone(self) -> None:
        session = start_session(self.user, self.upper, now=timezone.now())
        for session_set in SessionSet.objects.filter(session_exercise__session=session):
            log_set(session_set, 8, None, reps_in_reserve=1)
        self.open(reverse("training:muscles"))
        male = self.page.locator("svg.training-body-defs path").count()

        female = self.page.locator(".training-body-choice button[value=female]")
        box = female.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        female.click()
        self.page.wait_for_function(READY)

        expect(self.page.locator(".training-body-choice button[value=female]")).to_have_attribute(
            "aria-pressed", "true"
        )
        self.assertNotEqual(self.page.locator("svg.training-body-defs path").count(), male)
        expect(self.page.locator(".training-figure svg")).to_have_count(2)
        expect(self.page.locator("use.training-level-3").first).to_be_visible()  # her chest, shaded too
        self.assert_fits_the_screen()
        self.assert_no_js_errors()

    def test_editing_an_exercises_muscles_with_chips(self) -> None:
        self.open(reverse("training:exercises"))
        row = self.page.locator("li.training-row", has_text="Barbell row")
        expect(row).to_contain_text("Lats, upper back; also rear delts, biceps")

        row.locator("button[aria-label='Actions for Barbell row']").click()
        row.locator("button:has-text('muscles')").click()
        biceps = row.locator("button.training-muscle-chip", has_text="Biceps")
        expect(biceps).to_have_class("training-muscle-chip is-secondary")
        biceps.click()  # secondary -> off
        calves = row.locator("button.training-muscle-chip", has_text="Calves")
        calves.click()  # off -> primary
        calves.click()  # primary -> secondary
        box = calves.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        self.assert_fits_the_screen()
        row.locator(".training-muscle-editor button[type=submit]").click()

        row = self.page.locator("li.training-row", has_text="Barbell row")
        expect(row).to_contain_text("Lats, upper back; also rear delts, calves")
        self.assert_no_js_errors()

    def test_an_editor_loads_by_keyboard_and_gives_focus_back(self) -> None:
        self.open(reverse("training:exercises"))
        row = self.page.locator("li.training-row", has_text="Barbell row")
        actions = row.locator("button[aria-label='Actions for Barbell row']")
        expect(row.locator("input[name=name]")).to_have_count(0)

        actions.press("Enter")
        row.get_by_role("button", name="rename or change kind").press("Enter")
        name = row.get_by_label("Name")
        expect(name).to_be_focused()
        self.page.keyboard.press("Escape")
        expect(actions).to_be_focused()
        expect(name).to_have_count(0)

        actions.click()
        row.get_by_role("button", name="archive").click()
        self.wait_for_scripts()
        self.page.locator("summary", has_text="archived").click()
        actions.click()
        row.get_by_role("button", name="muscles").click()
        row.get_by_role("button", name="cancel").click()
        expect(actions).to_be_focused()
        self.assert_accessible()
        self.assert_no_js_errors()

    def test_a_set_logged_with_reps_in_reserve(self) -> None:
        session = start_session(self.user, self.upper)
        self.open(reverse("training:session", args=[session.pk]))
        first = self.page.locator("li.training-card").nth(0).locator("li.training-set").nth(0)

        first.locator("input[name=weight]").fill("60")
        first.locator("input[name=reps]").fill("8")
        first.locator("select[name=reps_in_reserve]").select_option("1")
        first.locator("button[aria-label='Log set 1']").click()

        expect(self.page.locator("li.training-card").nth(0).locator("li.training-set").nth(0)).to_contain_text(
            "60 kg × 8 · RIR 1"
        )
        self.assertEqual(SessionSet.objects.get(session_exercise__position=1, position=1).reps_in_reserve, 1)
        self.assert_fits_the_screen()
        self.assert_no_js_errors()

    def test_the_plan_and_the_editor_map_their_muscles_and_the_editor_follows_its_changes(self) -> None:
        self.open(reverse("training:plan"))
        expect(self.page.locator(".training-involvement svg")).to_have_count(2)
        expect(self.page.locator(".training-body-map-thumb svg")).to_have_count(2)
        expect(self.page.locator(".training-involvement-top")).to_contain_text("Chest")
        self.assert_fits_the_screen()

        self.open(reverse("training:workout", args=[self.upper.pk]))
        muscles = self.page.locator("#workout-muscles")
        expect(muscles.locator(".training-involvement-top li").first).to_have_text("Chest2")  # ties in muscle order
        bench = self.page.locator(".training-card", has_text="Bench press")
        bench.locator("button:has-text('edit')").click()
        bench.locator("button:has-text('+ set')").click()
        bench.locator("button:has-text('+ set')").click()
        bench.locator("button:has-text('save')").click()
        expect(muscles.locator(".training-involvement-top li").first).to_have_text("Chest4")
        self.assert_fits_the_screen()
        self.assert_no_js_errors()
