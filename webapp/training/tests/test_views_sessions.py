from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from training.models import Exercise, SessionExercise, SessionSet, WorkoutSession
from training.services.sessions import finish_session, start_session

from .factories import WARMUP_10, WORK_6_8, day, make_exercise, make_program, make_workout, train


class SessionViewTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("lifter", password="pw"))
        self.bench = make_exercise("Bench press")
        self.pull_up = make_exercise("Pull-up", Exercise.Kind.BODYWEIGHT)
        self.program = make_program("Upper/Lower")
        self.upper = make_workout(
            self.program, "Upper A", [(self.bench, [WARMUP_10, WORK_6_8]), (self.pull_up, [WORK_6_8])]
        )
        self.lower = make_workout(self.program, "Lower A")

    def get(self, view: str, *args: Any) -> Any:
        return self.client.get(reverse(f"training:{view}", args=args))

    def post(self, view: str, *args: Any, follow: bool = False, **data: Any) -> Any:
        return self.client.post(reverse(f"training:{view}", args=args), data, follow=follow)

    def started(self) -> WorkoutSession:
        return start_session(self.upper, now=day(0))

    def set_of(self, session: WorkoutSession, exercise: Exercise, position: int = 1) -> SessionSet:
        return SessionSet.objects.get(
            session_exercise__session=session, session_exercise__exercise=exercise, position=position
        )

    # ---- today ----

    def test_today_without_a_program_points_to_the_plan(self) -> None:
        self.program.delete()

        response = self.get("home")

        self.assertContains(response, reverse("training:plan"))
        self.assertContains(response, "start an empty session")
        self.assertContains(response, "No workouts yet")

    def test_today_suggests_the_next_workout_and_lists_the_others(self) -> None:
        train(self.upper, day(0), {self.bench: [(10, "40")]})

        response = self.get("home")

        self.assertEqual(response.context["suggested"], self.lower)
        self.assertEqual([w for w, _ in response.context["others"]], [self.upper])
        self.assertContains(response, "start Lower A")
        self.assertContains(response, "Recent sessions")
        self.assertEqual(response.context["recent"][0].done, 1)
        self.assertContains(response, reverse("training:session_delete", args=[response.context["recent"][0].pk]))

    def test_today_with_an_open_session_only_offers_to_continue(self) -> None:
        session = self.started()

        response = self.get("home")

        self.assertContains(response, "Continue Upper A")
        self.assertContains(response, reverse("training:session", args=[session.pk]))
        self.assertNotContains(response, "start an empty session")

    # ---- start, finish, delete ----

    def test_start_from_a_workout_or_empty(self) -> None:
        response = self.post("session_start", workout=self.upper.pk)
        session = WorkoutSession.objects.get()
        self.assertRedirects(response, reverse("training:session", args=[session.pk]))
        self.assertEqual(session.exercises.count(), 2)

        refused = self.post("session_start", follow=True)
        self.assertContains(refused, "already open")

        finish_session(session)
        self.post("session_start")
        self.assertEqual(WorkoutSession.objects.filter(title="").count(), 1)

    def test_the_session_page_shows_targets_and_last_time(self) -> None:
        train(self.upper, day(-2), {self.bench: [(10, "40"), (8, "82.5")]})
        session = self.started()

        response = self.get("session", session.pk)

        self.assertContains(response, "last 82.5 kg &times; 8")
        self.assertContains(response, "6&ndash;8 reps")
        self.assertContains(response, 'placeholder="82.5"')
        self.assertContains(response, "+ kg")  # the pull-up's added load
        self.assertContains(response, "finish session")
        self.assertIsNone(response.context["summary"])

    def test_finish_shows_the_summary_and_the_page_stays_editable(self) -> None:
        session = self.started()
        self.post("set_log", self.set_of(session, self.bench).pk, reps="10", weight="40")

        response = self.post("session_finish", session.pk, follow=True)

        session.refresh_from_db()
        self.assertIsNotNone(session.finished_at)
        self.assertContains(response, "1</span> of 3 sets done")
        self.assertNotContains(response, "finish session")
        self.assertContains(response, reverse("training:set_log", args=[self.set_of(session, self.pull_up).pk]))
        self.assertContains(self.post("session_finish", session.pk, follow=True), "already finished")

    def test_delete_an_open_or_a_finished_session(self) -> None:
        kept = train(self.upper, day(0), {self.bench: [(10, "40")]})
        done = train(self.lower, day(1), {})
        session = self.started()

        for target in (session, done):
            response = self.post("session_delete", target.pk)
            self.assertEqual(response["HX-Redirect"], reverse("training:home"))

        self.assertEqual(list(WorkoutSession.objects.all()), [kept])
        self.assertContains(self.get("session", kept.pk), reverse("training:session_delete", args=[kept.pk]))
        self.assertEqual(self.post("session_delete", done.pk).status_code, 404)

    # ---- a set: answers with its row ----

    def test_logging_a_set_answers_with_its_row_and_accepts_a_decimal_comma(self) -> None:
        session = self.started()
        session_set = self.set_of(session, self.bench, 2)

        response = self.post("set_log", session_set.pk, reps="8", weight=" 82,5 ")

        self.assertTemplateUsed(response, "training/partials/session_set.html")
        self.assertContains(response, "82.5 kg &times; 8")
        session_set.refresh_from_db()
        self.assertEqual((session_set.reps, session_set.weight), (8, Decimal("82.5")))
        self.assertIsNotNone(session_set.done_at)

    def test_bodyweight_needs_no_weight_but_weighted_does(self) -> None:
        session = self.started()

        bodyweight = self.post("set_log", self.set_of(session, self.pull_up).pk, reps="7", weight="")
        weighted = self.post("set_log", self.set_of(session, self.bench).pk, reps="10", weight="")
        no_reps = self.post("set_log", self.set_of(session, self.bench).pk, reps="", weight="40")
        bad = self.post("set_log", self.set_of(session, self.bench).pk, reps="10", weight="heavy")

        self.assertContains(bodyweight, "BW &times; 7")
        self.assertContains(weighted, "Enter the weight.")
        self.assertContains(no_reps, "Enter the reps.")
        self.assertContains(bad, "isn&#x27;t a number of kg")
        self.assertContains(bad, 'value="heavy"')  # what was typed stays
        self.assertIsNone(self.set_of(session, self.bench).done_at)

    def test_undo_and_correct_a_set(self) -> None:
        session = self.started()
        session_set = self.set_of(session, self.bench)
        self.post("set_log", session_set.pk, reps="10", weight="40")

        corrected = self.post("set_log", session_set.pk, reps="12", weight="40")
        self.assertContains(corrected, "40 kg &times; 12")

        undone = self.post("set_unlog", session_set.pk)
        self.assertContains(undone, reverse("training:set_log", args=[session_set.pk]))
        self.assertIsNone(self.set_of(session, self.bench).done_at)

    # ---- an exercise: answers with its card ----

    def test_card_actions_answer_with_the_card(self) -> None:
        session = self.started()
        bench, pull_up = SessionExercise.objects.filter(session=session)

        added = self.post("set_add", bench.pk)
        self.assertTemplateUsed(added, "training/partials/session_exercise.html")
        extra = bench.sets.get(position=3)
        self.assertContains(added, reverse("training:set_remove", args=[extra.pk]))

        removed = self.post("set_remove", extra.pk)
        self.assertNotContains(removed, reverse("training:set_remove", args=[extra.pk]))
        refused = self.post("set_remove", bench.sets.get(position=1).pk)
        self.assertContains(refused, "planned set stays")

        skipped = self.post("session_exercise_skip", pull_up.pk, skipped="1")
        self.assertContains(skipped, "unskip")
        self.post("session_exercise_skip", pull_up.pk, skipped="0")
        self.post("set_log", bench.sets.get(position=1).pk, reps="10", weight="40")
        self.assertContains(self.post("session_exercise_skip", bench.pk, skipped="1"), "undo them to skip")

    def test_swapping_by_name(self) -> None:
        session = self.started()
        bench = SessionExercise.objects.get(session=session, exercise=self.bench)

        swapped = self.post("session_exercise_swap", bench.pk, name="Dumbbell press", kind="weighted")
        empty = self.post("session_exercise_swap", bench.pk, name="")

        self.assertContains(swapped, "instead of Bench press")
        self.assertContains(empty, "Name the exercise to do instead.")
        bench.refresh_from_db()
        self.assertEqual(bench.exercise.name, "Dumbbell press")

    def test_adding_an_exercise_answers_with_the_list(self) -> None:
        session = self.started()

        added = self.post("session_exercise_add", session.pk, name="Face pull", kind="weighted")
        empty = self.post("session_exercise_add", session.pk, name="")

        self.assertTemplateUsed(added, "training/partials/session_list.html")
        self.assertEqual(
            [c["item"].exercise.name for c in added.context["cards"]], ["Bench press", "Pull-up", "Face pull"]
        )
        self.assertTrue(added.context["cards"][2]["added"])
        self.assertContains(empty, "Name the exercise to add.")

    def test_a_free_session_with_no_exercises_invites_to_add(self) -> None:
        response = self.get("session", start_session(None, now=day(0) + timedelta(hours=1)).pk)

        self.assertContains(response, "Free session")
        self.assertContains(response, "Nothing planned")
