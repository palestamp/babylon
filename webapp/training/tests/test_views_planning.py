import json
from typing import Any

from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse

from training.models import Exercise, Muscle, PlannedExercise, Program, SetType, Workout
from training.services.muscles import set_muscles
from training.views.planning import PLAN_CHANGED, PLAN_ORDER

from .factories import WARMUP_10, WORK_6_8, day, lifter, make_exercise, make_program, make_workout, train


class PlanningViewTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(lifter())
        self.bench = make_exercise("Bench press")
        self.row = make_exercise("Barbell row")
        self.program = make_program("Upper/Lower")
        self.workout = make_workout(
            self.program, "Upper A", [(self.bench, [WARMUP_10, WORK_6_8]), (self.row, [WORK_6_8])]
        )

    def get(self, view: str, *args: Any) -> Any:  # the test client response, which also carries `context`
        return self.client.get(reverse(f"training:{view}", args=args))

    def post(self, view: str, *args: Any, follow: bool = False, **data: Any) -> Any:
        return self.client.post(reverse(f"training:{view}", args=args), data, follow=follow)

    def planned(self, exercise: Exercise) -> PlannedExercise:
        return PlannedExercise.objects.get(workout=self.workout, exercise=exercise)

    # ---- pages ----

    def test_pages_need_a_login(self) -> None:
        self.client.logout()

        for url in (
            reverse("training:plan"),
            reverse("training:workout", args=[self.workout.pk]),
            reverse("training:exercises"),
        ):
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_plan_shows_programs_with_their_rotation(self) -> None:
        make_program("5/3/1", active=False)

        response = self.get("plan")

        self.assertContains(response, "Upper/Lower")
        self.assertContains(response, "5/3/1")
        self.assertContains(response, reverse("training:workout", args=[self.workout.pk]))
        self.assertContains(response, "Bench press, Barbell row")
        self.assertContains(response, "make active")
        self.assertContains(response, "training-wide")

    def test_the_workout_editor_shows_each_exercise_and_its_sets(self) -> None:
        response = self.get("workout", self.workout.pk)

        self.assertContains(response, "Bench press")
        self.assertContains(response, "warm-up 10")
        self.assertContains(response, "6&ndash;8")
        self.assertContains(response, 'id="sets-')
        self.assertContains(response, '<option value="Barbell row">', html=False)

    def test_the_plan_maps_the_muscles_of_each_program_and_workout(self) -> None:
        set_muscles(self.bench, ["chest"], ["triceps"])
        set_muscles(self.row, ["upper_back"], ["biceps"])
        lower = make_workout(self.program, "Lower A")  # nothing planned: no map

        response = self.get("plan")

        row = response.context["programs"][0]
        self.assertEqual(row["involvement"].sets, {"chest": 1, "triceps": 0.5, "upper_back": 1, "biceps": 0.5})
        self.assertEqual(row["involvement"].scale.unit, "sets a rotation")
        (upper, upper_involvement), (empty, empty_involvement) = row["workouts"]
        self.assertEqual((upper, empty), (self.workout, lower))
        self.assertEqual(upper_involvement.scale.unit, "sets a session")
        self.assertTrue(empty_involvement.empty)
        self.assertContains(response, 'aria-label="Muscles the program works, front"')
        self.assertContains(response, 'aria-label="Upper A, back"')
        self.assertNotContains(response, 'aria-label="Lower A, back"')
        self.assertContains(response, "<title>Chest: 1 set</title>", count=2)  # the program's and the workout's front
        self.assertContains(response, 'id="body-front-chest"', count=1)  # the shapes once

    def test_the_workout_editor_maps_its_muscles_and_reloads_them_after_a_change(self) -> None:
        set_muscles(self.bench, ["chest"], ["triceps"])

        page = self.get("workout", self.workout.pk)
        alone = self.get("workout_muscles", self.workout.pk)

        self.assertEqual(page.context["involvement"].sets, {"chest": 1, "triceps": 0.5})
        self.assertContains(page, 'hx-trigger="training-plan-changed from:body"')
        self.assertTemplateUsed(alone, "training/partials/workout_muscles.html")
        self.assertContains(alone, "Chest")

        saved = self.post(
            "planned_save", self.planned(self.bench).pk, type=["working"] * 2, reps_min=["5", "5"], reps_max=["", ""]
        )
        refused = self.post(
            "planned_save", self.planned(self.bench).pk, type=["working"], reps_min=["x"], reps_max=[""]
        )
        added = self.post("planned_add", self.workout.pk, name="Squat", kind="weighted")
        removed = self.post("planned_delete", self.planned(self.row).pk)

        for response in (saved, added, removed):
            self.assertIn(PLAN_CHANGED, json.loads(response.headers["HX-Trigger"]))
        self.assertNotIn("HX-Trigger", refused.headers)  # nothing changed
        self.assertEqual(self.get("workout_muscles", self.workout.pk).context["involvement"].sets["chest"], 2)

    def test_a_workout_without_muscles_says_how_to_get_them(self) -> None:
        self.assertContains(self.get("workout", self.workout.pk), "No muscles yet")

    def test_exercises_lists_active_and_archived_and_offers_delete_only_when_unused(self) -> None:
        curl = make_exercise("Curl")
        old = make_exercise("Upright row")
        old.archived = True
        old.save()

        response = self.get("exercises")

        self.assertEqual(
            [row["exercise"].name for row in response.context["active"]], ["Barbell row", "Bench press", "Curl"]
        )
        self.assertEqual([row["exercise"].name for row in response.context["archived"]], ["Upright row"])
        self.assertContains(response, "in 1 workout")
        self.assertContains(response, reverse("training:exercise_delete", args=[curl.pk]))
        self.assertNotContains(response, reverse("training:exercise_delete", args=[self.bench.pk]))

    # ---- programs and workouts: posts and a reload ----

    def test_program_actions(self) -> None:
        response = self.post("program_new", name="5/3/1")
        other = Program.objects.get(name="5/3/1")
        self.assertRedirects(response, f"{reverse('training:plan')}#program-{other.pk}", fetch_redirect_response=False)

        self.post("program_rename", other.pk, name="Wendler 5/3/1")
        self.post("program_activate", other.pk)
        other.refresh_from_db()
        self.assertEqual((other.name, other.active), ("Wendler 5/3/1", True))

        response = self.post("program_delete", other.pk)
        self.assertEqual(response["HX-Redirect"], reverse("training:plan"))
        self.assertFalse(Program.objects.filter(pk=other.pk).exists())

    def test_a_nameless_program_or_workout_is_refused_with_a_message(self) -> None:
        self.assertContains(self.post("program_new", name="", follow=True), "A program needs a name.")
        self.assertContains(self.post("workout_add", self.program.pk, name=" ", follow=True), "A workout needs a name.")
        self.assertContains(
            self.post("program_rename", self.program.pk, name="", follow=True), "A program needs a name."
        )
        self.assertContains(self.post("workout_edit", self.workout.pk, name="", follow=True), "A workout needs a name.")

    def test_adding_a_workout_opens_its_editor(self) -> None:
        response = self.post("workout_add", self.program.pk, name="Lower A")

        added = Workout.objects.get(name="Lower A")
        self.assertRedirects(response, reverse("training:workout", args=[added.pk]))
        self.assertEqual(added.position, 2)

    def test_workout_edit_reorder_and_delete(self) -> None:
        lower = make_workout(self.program, "Lower A")

        self.post("workout_edit", self.workout.pk, name="Upper A (heavy)", note="Long rests")
        self.post("workout_reorder", lower.pk, direction="up")
        warned = self.post("workout_reorder", lower.pk, direction="up", follow=True)

        self.assertContains(warned, "It is already first.")
        self.assertEqual(list(self.program.workouts.values_list("name", flat=True)), ["Lower A", "Upper A (heavy)"])
        self.assertEqual(Workout.objects.get(pk=self.workout.pk).note, "Long rests")
        response = self.post("workout_delete", lower.pk)
        self.assertEqual(response["HX-Redirect"], reverse("training:plan"))
        self.assertEqual(list(self.program.workouts.values_list("position", flat=True)), [1])

    # ---- the workout editor: HTMX partials ----

    def test_adding_a_known_exercise_answers_with_its_card_open(self) -> None:
        response = self.post("planned_add", self.workout.pk, name="barbell row")

        self.assertTemplateNotUsed(response, "training/partials/exercise_list.html")
        added = self.workout.exercises.get(position=3)
        self.assertEqual(added.exercise, self.row)
        self.assertEqual(response.context["card"]["planned"], added)
        self.assertTrue(response.context["card"]["editing"])

    def test_adding_a_new_name_creates_the_exercise_of_the_chosen_kind(self) -> None:
        self.post("planned_add", self.workout.pk, name="Dips", kind="bodyweight")

        self.assertEqual(Exercise.objects.get(name="Dips").kind, Exercise.Kind.BODYWEIGHT)

    def test_adding_without_a_name_answers_with_the_problem(self) -> None:
        response = self.post("planned_add", self.workout.pk, name="")

        self.assertContains(response, "Name the exercise to add.")
        self.assertEqual(self.workout.exercises.count(), 2)

    def test_saving_the_sets_returns_the_card_in_view_mode(self) -> None:
        planned = self.planned(self.bench)

        response = self.post(
            "planned_save",
            planned.pk,
            type=["warmup", "working", "working"],
            reps_min=["10", "5", "5"],
            reps_max=["", "5", "8"],
        )

        self.assertTemplateUsed(response, "training/partials/exercise_card.html")
        self.assertFalse(response.context["card"]["editing"])
        self.assertEqual(
            list(planned.sets.values_list("type", "reps_min", "reps_max")),
            [(SetType.WARMUP, 10, 10), (SetType.WORKING, 5, 5), (SetType.WORKING, 5, 8)],
        )

    def test_bad_rows_come_back_in_the_editor_as_sent(self) -> None:
        planned = self.planned(self.bench)

        response = self.post(
            "planned_save", planned.pk, type=["working", "working"], reps_min=["8", ""], reps_max=["6", ""]
        )

        card = response.context["card"]
        self.assertTrue(card["editing"])
        self.assertEqual(len(card["errors"]), 2)
        self.assertContains(response, "Set 1: The most reps can&#x27;t be fewer than the fewest.")
        self.assertEqual(
            card["rows"], [{"type": "working", "min": "8", "max": "6"}, {"type": "working", "min": "", "max": ""}]
        )
        self.assertEqual(planned.sets.count(), 2)  # unchanged

    def test_no_rows_or_ragged_rows_are_refused(self) -> None:
        planned = self.planned(self.bench)

        empty = self.post("planned_save", planned.pk)
        ragged = self.post("planned_save", planned.pk, type=["working"], reps_min=["8", "9"], reps_max=[""])

        self.assertContains(empty, "Keep at least one set")
        self.assertContains(ragged, "not sent whole")

    def test_moving_and_removing_answer_with_the_order_alone(self) -> None:
        bench, row = self.planned(self.bench), self.planned(self.row)

        moved = self.post("planned_reorder", row.pk, direction="up")
        refused = self.post("planned_reorder", row.pk, direction="up")
        removed = self.post("planned_delete", bench.pk)

        def order(response: HttpResponse) -> list[int]:
            return list(json.loads(response.headers["HX-Trigger"])[PLAN_ORDER]["order"])

        self.assertEqual((moved.content, order(moved)), (b"", [row.pk, bench.pk]))
        self.assertContains(refused, "It is already first.")
        self.assertEqual(refused.headers["HX-Retarget"], "#list-error")
        self.assertEqual((removed.content, order(removed)), (b"", [row.pk]))

    def test_renaming_in_place_answers_with_the_heading(self) -> None:
        url = reverse("training:workout_edit", args=[self.workout.pk])

        response = self.client.post(url, {"name": "Upper B", "note": ""}, headers={"HX-Request": "true"})

        self.assertContains(response, "Upper B")
        self.assertIn("training-renamed", response.headers["HX-Trigger"])

    # ---- the catalogue ----

    def test_catalogue_actions(self) -> None:
        self.post("exercise_new", name="Dips", load="added")
        dips = Exercise.objects.get(name="Dips")
        self.post("exercise_edit", dips.pk, name="Ring dips", kind="bodyweight")
        self.post("exercise_archive", dips.pk, archived="1")
        dips.refresh_from_db()
        self.assertEqual((dips.name, dips.archived), ("Ring dips", True))
        self.post("exercise_archive", dips.pk, archived="0")

        response = self.post("exercise_delete", dips.pk)

        self.assertEqual(response["HX-Redirect"], reverse("training:exercises"))
        self.assertFalse(Exercise.objects.filter(pk=dips.pk).exists())

    def test_a_new_exercise_says_what_its_kg_mean_and_returns_to_its_row(self) -> None:
        for load, kind in (
            ("total", "weighted"),
            ("per_hand", "weighted"),
            ("added", "bodyweight"),
            ("assistance", "bodyweight"),
        ):
            with self.subTest(load=load):
                response = self.post("exercise_new", name=f"Move {load}", load=load)
                made = Exercise.objects.get(name=f"Move {load}")
                self.assertRedirects(response, f"{reverse('training:exercises')}#exercise-{made.pk}")
                self.assertEqual((made.load, made.kind), (load, kind))

    def test_a_new_exercise_has_the_muscles_chosen_or_those_of_its_name(self) -> None:
        untouched: dict[str, Any] = {f"muscle_{muscle}": "" for muscle in Muscle.values}
        self.post("exercise_new", name="Leg press", load="total", **untouched)
        self.post(
            "exercise_new",
            name="Hack squat",
            load="total",
            **untouched | {"muscle_quads": "primary", "muscle_abs": "x"},
        )

        self.assertEqual(Exercise.objects.get(name="Leg press").muscles.count(), 2)
        hack = Exercise.objects.get(name="Hack squat")
        self.assertEqual(list(hack.muscles.values_list("muscle", "role")), [("quads", "primary")])

    def test_a_refused_new_exercise_keeps_what_was_entered(self) -> None:
        Exercise.objects.create(name="Lunge", archived=True)
        before = Exercise.objects.count()
        for name, load, field, why in (
            ("bench PRESS", "per_hand", "name", "already has Bench press."),
            ("lunge", "per_hand", "name", "already has Lunge, archived."),
            ("  ", "per_hand", "name", "required"),
            ("x" * 101, "per_hand", "name", "at most 100"),
            ("Curl", "", "load", "Choose what you log"),
        ):
            with self.subTest(name=name):
                page = self.post("exercise_new", name=name, load=load, muscle_biceps="secondary")
                self.assertContains(page, why, status_code=400)
                self.assertEqual(list(page.context["form"].errors), [field])
                self.assertEqual(page.context["roles"], {"biceps": "secondary"})
                self.assertContains(page, f'value="{name}"' if name.strip() else 'name="name"', status_code=400)
                self.assertContains(page, "required checked", count=1 if load else 0, status_code=400)
        self.assertEqual(Exercise.objects.count(), before)

    def test_an_empty_catalogue_shows_where_to_add(self) -> None:
        self.assertEqual(self.post("exercise_new").status_code, 400)
        Program.objects.all().delete()
        Exercise.objects.all().delete()

        self.assertContains(self.get("exercises"), "Add exercise")

    def test_catalogue_refusals_are_messages(self) -> None:
        train(None, day(0), {self.bench: [(5, "60")]})

        self.assertContains(self.post("exercise_edit", self.row.pk, name="", kind="weighted", follow=True), "required")
        self.post("exercise_delete", self.bench.pk)
        self.assertContains(self.get("exercises"), "archive it instead")
