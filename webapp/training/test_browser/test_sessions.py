import re

from django.urls import reverse
from playwright.sync_api import Locator, Route, expect

from training.models import Exercise, SessionSet, SetType, WorkoutSession
from training.services.planning import SetRow, add_planned_exercise, add_workout, create_program, save_planned_sets
from training.services.sessions import start_session
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestSession(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        program = create_program(self.user, "Upper/Lower")
        self.upper = add_workout(program, "Upper A")
        add_workout(program, "Lower A")
        for name, kind, sets in (
            ("Bench press", Exercise.Kind.WEIGHTED, 2),
            ("Pull-up", Exercise.Kind.BODYWEIGHT, 1),
            ("Barbell row", Exercise.Kind.WEIGHTED, 1),
        ):
            planned = add_planned_exercise(self.upper, Exercise.objects.create(name=name, kind=kind))
            save_planned_sets(planned, [SetRow(SetType.WORKING, 6, 8)] * sets)
        self.set_viewport("mobile")

    def open(self, path: str) -> None:
        """Go to a page and wait for Alpine, which removes every `x-cloak` once it has started."""
        self.page.goto(self.url(path))
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")

    def card(self, name: str) -> object:
        return self.page.locator("li.training-card", has=self.page.locator(".training-card-title", has_text=name))

    def assert_fits_the_screen(self) -> None:
        overflow = self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(overflow, 0)

    def test_a_whole_session_on_a_phone(self) -> None:
        self.accept_dialogs()
        self.open(reverse("training:home"))
        self.page.click("button:has-text('start Upper A')")
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")
        expect(self.page.locator("h1.training-title")).to_have_text("Upper A")
        self.assert_fits_the_screen()

        # log both bench sets; each tick saves and swaps only its row
        bench = self.page.locator("li.training-card").nth(0)
        first, second = bench.locator("li.training-set").nth(0), bench.locator("li.training-set").nth(1)
        second.locator("input[name=weight]").fill("60")  # typed ahead: stays while set 1 is logged
        first.locator("input[name=weight]").fill("60")
        first.locator("input[name=reps]").fill("8")
        tick = first.locator("button[aria-label='Log set 1']")
        box = tick.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        tick.click()
        expect(bench.locator("li.training-set").nth(0)).to_contain_text("60 kg × 8")
        expect(second.locator("input[name=weight]")).to_have_value("60")
        second.locator("input[name=reps]").fill("7")
        second.locator("button[aria-label='Log set 2']").click()
        expect(bench.locator(".training-set-done")).to_have_count(2)

        # a mistake: correct the first set
        done = bench.locator("li.training-set").nth(0)
        done.locator("button:has-text('edit')").click()
        done.locator("input[name=reps]").fill("9")
        done.locator("button[aria-label='Log set 1']").click()
        expect(bench.locator("li.training-set").nth(0)).to_contain_text("60 kg × 9")

        # swap the row, skip the pull-ups, add face pulls
        row = self.page.locator("li.training-card").nth(2)
        row.locator("button[aria-label='Actions for Barbell row']").click()
        row.locator("button:has-text('swap for another exercise')").click()
        row.locator("input[name=name]").fill("Dumbbell row")
        row.locator(".training-swap button[type=submit]").click()
        expect(self.page.locator("li.training-card").nth(2)).to_contain_text("instead of Barbell row")

        pull_up = self.page.locator("li.training-card").nth(1)
        pull_up.locator("button[aria-label='Actions for Pull-up']").click()
        pull_up.locator(".training-menu-items button:has-text('skip')").click()
        expect(self.page.locator("li.training-card").nth(1)).to_contain_text("skipped")

        self.page.locator("summary", has_text="add an exercise").click()
        self.page.fill("input[aria-label='Exercise to add']", "Face pull")
        self.page.locator(".training-add-exercise button[type=submit]").click()
        expect(self.page.locator("li.training-card")).to_have_count(4)
        self.assert_fits_the_screen()

        # finish: the summary, and today moves on to the next workout
        self.page.click("button:has-text('finish session')")
        expect(self.page.locator(".training-summary")).to_contain_text("2 of 4 sets done")
        expect(self.page.locator(".training-summary")).to_contain_text("skipped: Pull-up")
        expect(self.page.locator(".training-summary")).to_contain_text("Dumbbell row instead of Barbell row")
        session = WorkoutSession.objects.get()
        self.assertIsNotNone(session.finished_at)
        self.assertEqual(SessionSet.objects.filter(done_at__isnull=False).count(), 2)

        self.open(reverse("training:home"))
        expect(self.page.locator("button:has-text('start Lower A')")).to_be_visible()
        expect(self.page.locator(".training-rows").last).to_contain_text("Upper A")
        self.assert_no_js_errors()

    def test_a_recent_session_is_deleted_from_today(self) -> None:
        self.accept_dialogs()
        self.open(reverse("training:home"))
        self.page.click("button:has-text('start Upper A')")
        self.page.click("button:has-text('finish session')")
        self.page.click("button:has-text('skip Upper A')")  # nothing was done, so it asks
        self.open(reverse("training:home"))

        recent = self.page.locator(".training-row", has_text="Upper A")
        recent.locator("button[aria-label^='Actions for Upper A']").click()
        recent.locator("button:has-text('delete')").click()

        expect(self.page.locator("text=Recent sessions")).to_have_count(0)
        self.assertFalse(WorkoutSession.objects.exists())
        self.assert_fits_the_screen()
        self.assert_no_js_errors()

    def test_last_time_is_a_hint_and_a_wrong_entry_is_explained(self) -> None:
        self.open(reverse("training:home"))
        self.page.click("button:has-text('start Upper A')")
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")

        first = self.page.locator("li.training-card").nth(0).locator("li.training-set").nth(0)
        first.locator("input[name=reps]").fill("8")
        first.locator("button[aria-label='Log set 1']").click()
        expect(self.page.locator("li.training-card").nth(0).locator("li.training-set").nth(0)).to_contain_text(
            "Enter the weight."
        )
        self.assert_no_js_errors()

    def start(self) -> None:
        self.open(reverse("training:home"))
        self.page.click("button:has-text('start Upper A')")
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")

    def test_typed_numbers_survive_adding_sets_exercises_and_refusals(self) -> None:
        self.start()
        cards = self.page.locator("li.training-card")
        bench, row = cards.nth(0), cards.nth(2)
        typed = bench.locator("li.training-set").nth(1).locator("input[name=weight]")
        elsewhere = row.locator("input[name=reps]")
        typed.fill("72,5")
        elsewhere.fill("7")

        bench.get_by_role("button", name="Add a set of Bench press").click()
        expect(bench.locator("li.training-set")).to_have_count(3)
        self.page.locator("summary", has_text="add an exercise").click()
        self.page.fill("input[aria-label='Exercise to add']", "Face pull")
        self.page.locator(".training-add-exercise button[type=submit]").click()
        expect(cards).to_have_count(4)
        bench.locator("li.training-set").nth(2).get_by_role("button", name="Remove set 3").click()
        expect(bench.locator("li.training-set")).to_have_count(2)

        expect(typed).to_have_value("72,5")
        expect(elsewhere).to_have_value("7")
        expect(self.page.locator("#session-progress")).to_contain_text("0 of 5 sets done")
        self.assert_no_js_errors()

    def test_last_time_fills_only_what_is_empty(self) -> None:
        self.accept_dialogs()
        self.start()
        first = self.page.locator("li.training-card").nth(0).locator("li.training-set").nth(0)
        first.locator("input[name=weight]").fill("72.5")
        first.locator("input[name=reps]").fill("7")
        first.locator("button[aria-label='Log set 1']").click()
        expect(self.page.locator(".training-set-done")).to_have_count(1)
        self.page.click("button:has-text('finish session')")
        expect(self.page.locator(".training-summary")).to_be_visible()

        again = start_session(self.user, self.upper)  # (Today suggests the next workout by now)
        self.open(reverse("training:session", args=[again.pk]))
        expect(self.page.locator("#session-progress")).to_contain_text("0 of 4")
        first = self.page.locator("li.training-card").nth(0).locator("li.training-set").nth(0)
        first.locator("input[name=reps]").fill("6")
        first.get_by_role("button", name="use last 72.5 kg × 7").click()
        expect(first.locator("input[name=weight]")).to_have_value("72.5")
        expect(first.locator("input[name=reps]")).to_have_value("6")
        first.locator("button[aria-label='Log set 1']").click()
        expect(self.page.locator("#session-progress")).to_contain_text("1 of 4")
        self.assert_fits_the_screen()
        self.assert_accessible()

    def test_finishing_waits_for_a_save_on_its_way_and_stops_when_it_fails(self) -> None:
        self.accept_dialogs()
        self.start()
        first = self.page.locator("li.training-card").nth(0).locator("li.training-set").nth(0)
        first.locator("input[name=weight]").fill("60")
        first.locator("input[name=reps]").fill("8")
        held: list[Route] = []
        self.page.route("**/log/", held.append)
        first.locator("button[aria-label='Log set 1']").click()
        self.page.click("button:has-text('finish session')")
        held[0].fulfill(status=500, body="no")
        self.page.wait_for_timeout(300)
        self.assertIsNone(WorkoutSession.objects.get().finished_at)

        first.locator("button[aria-label='Log set 1']").click()
        self.page.click("button:has-text('finish session')")
        held[1].continue_()

        expect(self.page.locator(".training-summary")).to_contain_text("1 of 4 sets done")

    def log(self, card: Locator, number: int, reps: str, weight: str = "") -> None:
        row = card.locator("li.training-set").nth(number - 1)
        if weight:
            row.locator("input[name=weight]").fill(weight)
        row.locator("input[name=reps]").fill(reps)
        row.locator(f"button[aria-label='Log set {number}']").click()
        expect(card.locator("li.training-set").nth(number - 1)).to_have_class(re.compile("training-set-done"))

    def test_a_finished_exercise_folds_once_another_is_worked_on(self) -> None:
        self.start()
        cards = self.page.locator("li.training-card")
        bench, pull_up, row = cards.nth(0), cards.nth(1), cards.nth(2)
        folded = re.compile("training-card-folded")
        undo = bench.get_by_role("button", name="undo")
        self.log(bench, 1, "8", "60")
        expect(bench.locator(".training-fold")).to_be_hidden()  # a set is still to do
        self.log(pull_up, 1, "5")
        expect(bench).not_to_have_class(folded)
        self.log(bench, 2, "7", "62.5")
        expect(bench).not_to_have_class(folded)  # the last tick leaves its undo where it is
        expect(undo).to_have_count(2)
        expect(pull_up).to_have_class(folded)

        row.scroll_into_view_if_needed()
        row.locator("input[name=weight]").fill("50")
        row.locator("input[name=reps]").fill("10")
        self.page.evaluate("window.scrollTo(0, document.body.scrollHeight - innerHeight - 60)")
        before = row.bounding_box()
        self.log(row, 1, "10", "50")
        expect(bench).to_have_class(folded)
        after = row.bounding_box()
        assert before is not None and after is not None
        self.assertGreater(self.page.evaluate("window.scrollY"), 0)
        self.assertAlmostEqual(before["y"], after["y"], delta=3)
        expect(bench).to_contain_text("60 kg × 8")
        expect(bench).to_contain_text("62.5 kg × 7")
        expect(undo.first).to_be_hidden()
        self.assert_fits_the_screen()
        self.assert_accessible()

        # open it again to correct a set; it stays open while its numbers are being changed
        bench.get_by_role("button", name="show the sets of Bench press").click()
        bench.get_by_role("button", name="edit").first.click()
        bench.locator("input[name=reps]").first.fill("9")
        row.get_by_role("button", name="undo").click()
        self.log(row, 1, "11", "50")
        expect(bench.locator("input[name=reps]").first).to_have_value("9")
        expect(bench.locator("input[name=reps]").first).to_be_visible()

        self.page.reload()  # what is done starts folded
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")
        for card in (bench, pull_up, row):
            expect(card).to_have_class(folded)
        self.assert_no_js_errors()
