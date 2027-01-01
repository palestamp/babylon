from django.urls import reverse
from playwright.sync_api import expect

from training.models import Exercise, PlannedExercise, PlannedSet, SetType, Workout
from training.services.planning import add_planned_exercise, add_workout, create_program, find_or_create_exercise
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestPlanning(BrowserTestCase):
    def open(self, path: str) -> None:
        """Go to a page and wait for Alpine, which removes every `x-cloak` once it has started."""
        self.page.goto(self.url(path))
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")

    def assert_fits_the_screen(self) -> None:
        overflow = self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        self.assertLessEqual(overflow, 0)

    def test_build_a_workout_at_a_desk(self) -> None:
        self.set_viewport("desktop")
        self.accept_dialogs()
        self.open(reverse("training:plan"))

        self.page.fill("input[aria-label='New program name']", "Upper/Lower")
        self.page.click("button:has-text('add program')")
        expect(self.page.locator(".training-box-title")).to_contain_text("active")
        self.page.locator("summary", has_text="add a workout").click()
        self.page.fill("input[aria-label='Workout name']", "Upper A")
        self.page.click("button:has-text('add')")
        expect(self.page.locator("h1.training-title")).to_have_text("Upper A")

        # a name the catalogue doesn't know asks what it is; the new card opens in edit mode
        kind = self.page.locator("fieldset.training-choice")
        self.page.fill("#add-exercise-name", "Pull-up")
        expect(kind).to_be_visible()
        self.page.check("input[name=load][value=added]")
        self.page.locator(".training-add-exercise button[type=submit]").click()
        card = self.page.locator(".training-card", has_text="Pull-up")
        expect(card.locator(".training-set-row:not(.training-set-labels)")).to_have_count(3)

        # edit locally: a warm-up first, one more set, then save
        card.locator("select[name=type]").first.select_option("warmup")
        card.locator("input[name=reps_min]").first.fill("5")
        card.locator("input[name=reps_max]").first.fill("")
        card.locator("button:has-text('+ set')").click()
        expect(card.locator("select[name=type]")).to_have_count(4)
        card.locator("button:has-text('save')").click()
        card = self.page.locator(".training-card", has_text="Pull-up")
        expect(card.locator(".training-sets li")).to_have_text(["warm-up 5", "8–12", "8–12", "8–12"])
        planned = PlannedExercise.objects.get(exercise__name="Pull-up")
        self.assertEqual(Exercise.objects.get(name="Pull-up").kind, Exercise.Kind.BODYWEIGHT)
        self.assertEqual(planned.sets.filter(type=SetType.WARMUP).count(), 1)

        # a second exercise, moved first, then the first one removed
        self.page.fill("#add-exercise-name", "Bench press")
        expect(kind).to_be_visible()
        self.page.locator(".training-add-exercise button[type=submit]").click()
        bench = self.page.locator(".training-card", has_text="Bench press")
        bench.locator("button:has-text('cancel')").click()
        bench.locator("button[aria-label='Move up']").click()
        expect(self.page.locator(".training-card-title").first).to_contain_text("Bench press")
        self.page.locator(".training-card", has_text="Pull-up").locator("button[aria-label='Remove']").click()
        expect(self.page.locator(".training-card")).to_have_count(1)
        self.assertEqual(
            list(Workout.objects.get().exercises.values_list("exercise__name", flat=True)), ["Bench press"]
        )
        self.assert_no_js_errors()

    def test_cancel_puts_back_the_saved_sets(self) -> None:
        workout = add_workout(create_program(self.user, "Upper/Lower"), "Upper A")
        add_planned_exercise(workout, Exercise.objects.create(name="Bench press"))
        self.open(reverse("training:workout", args=[workout.pk]))

        card = self.page.locator(".training-card")
        card.locator("button:has-text('edit')").click()
        card.locator("button[aria-label='Remove set 1']").click()
        expect(card.locator("select[name=type]")).to_have_count(2)
        card.locator("button:has-text('cancel')").click()
        expect(card.locator(".training-sets li")).to_have_count(3)
        card.locator("button:has-text('edit')").click()
        expect(card.locator("select[name=type]")).to_have_count(3)
        self.assertEqual(PlannedSet.objects.count(), 3)
        self.assert_no_js_errors()

    def test_planning_pages_fit_a_phone(self) -> None:
        program = create_program(self.user, "A long program name to wrap on a phone")
        workout = add_workout(program, "Upper A")
        add_planned_exercise(workout, find_or_create_exercise("Bench press", "weighted"))  # with muscles: maps
        self.set_viewport("mobile")

        for url in (
            reverse("training:plan"),
            reverse("training:workout", args=[workout.pk]),
            reverse("training:exercises"),
        ):
            with self.subTest(url=url):
                self.open(url)
                self.assert_fits_the_screen()
        self.open(reverse("training:workout", args=[workout.pk]))
        self.page.locator(".training-card button:has-text('edit')").click()
        self.assert_fits_the_screen()
        remove = self.page.locator(".training-card button[aria-label='Remove set 1']")
        expect(remove).to_be_visible()
        box = remove.bounding_box()
        assert box is not None
        self.assertGreaterEqual(box["height"], 44)
        self.assert_no_js_errors()

    def test_an_open_card_keeps_its_rows_while_others_are_added_and_moved(self) -> None:
        workout = add_workout(create_program(self.user, "P"), "Day")
        for name in ("Bench press", "Barbell row"):
            add_planned_exercise(workout, Exercise.objects.create(name=name))
        self.accept_dialogs()
        self.page.goto(self.url(reverse("training:workout", args=[workout.pk])))
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")
        cards = self.page.locator("li.training-card")
        bench = cards.filter(has_text="Bench press")
        bench.get_by_role("button", name="edit").click()
        typed = bench.locator("input[name=reps_min]").first
        typed.fill("9")

        cards.filter(has_text="Barbell row").get_by_role("button", name="Move up").click()
        expect(cards.first).to_contain_text("Barbell row")
        expect(cards.first.get_by_role("button", name="Move up")).to_be_disabled()
        self.page.fill("#add-exercise-name", "Curl")
        self.page.locator(".training-add-exercise button[type=submit]").click()
        expect(cards).to_have_count(3)
        cards.filter(has_text="Barbell row").get_by_role("button", name="Remove", exact=True).click()
        expect(cards).to_have_count(2)

        expect(typed).to_have_value("9")
        expect(cards.first.locator(".training-row-place").first).to_have_text("1")
        self.assert_no_js_errors()

    def test_a_new_exercise_by_keyboard_on_a_phone(self) -> None:
        self.page.set_viewport_size({"width": 320, "height": 700})
        self.open(reverse("training:exercises"))
        add = self.page.get_by_role("link", name="Add exercise")
        expect(add).to_have_count(1)
        add.click()
        expect(self.page.get_by_role("heading", name="New exercise")).to_be_visible()
        self.wait_for_scripts()
        self.assert_fits_the_screen()
        self.assert_accessible()
        loads = self.page.get_by_role("group", name="What do you log with each set?").get_by_role("radio")
        expect(loads).to_have_count(4)
        for load in loads.all():
            expect(load).not_to_be_checked()

        Exercise.objects.create(name="Dip")
        self.page.get_by_label("Name").focus()
        self.page.keyboard.type("dip")
        self.page.keyboard.press("Tab")
        self.page.keyboard.press("ArrowDown")
        self.page.keyboard.press("ArrowDown")
        expect(self.page.get_by_role("radio", name="bodyweight, plus")).to_be_checked()
        chest = self.page.get_by_role("button", name="Chest")
        chest.focus()
        self.page.keyboard.press("Enter")
        expect(chest).to_have_accessible_name("chest: primary")
        self.page.get_by_role("button", name="save").click()

        expect(self.page.locator("#id_name_error")).to_contain_text("already has Dip")
        self.wait_for_scripts()
        expect(self.page.get_by_label("Name")).to_have_value("dip")
        expect(self.page.get_by_role("radio", name="bodyweight, plus")).to_be_checked()
        expect(chest).to_have_accessible_name("chest: primary")
        self.assert_fits_the_screen()
        self.assert_accessible()
        self.page.get_by_label("Name").fill("Ring dip")
        self.page.keyboard.press("Enter")

        made = self.page.locator(".training-catalogue-row", has_text="Ring dip")
        expect(made).to_contain_text("Chest")
        expect(made).to_be_in_viewport()
        self.assertEqual(Exercise.objects.get(name="Ring dip").load, "added")
        self.page.get_by_role("link", name="Add exercise").click()
        self.page.get_by_label("Name").fill("Nothing")
        self.page.get_by_role("link", name="cancel").click()
        expect(made).to_be_visible()
        self.assertEqual(Exercise.objects.count(), 2)
        self.assert_no_js_errors()
