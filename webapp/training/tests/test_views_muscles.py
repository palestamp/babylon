from datetime import timedelta
from typing import Any
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from training.models import Exercise, ExerciseMuscle, Program, SessionSet, SetType
from training.services import body_map
from training.services.planning import find_or_create_exercise
from training.services.sessions import add_session_exercise, log_set, start_session

from .factories import WORK_6_8, day, lifter, make_exercise, make_program, make_workout


class MuscleViewTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(lifter())

    def get(self, view: str, *args: Any) -> Any:
        return self.client.get(reverse(f"training:{view}", args=args))

    def post(self, view: str, *args: Any, follow: bool = False, **data: Any) -> Any:
        return self.client.post(reverse(f"training:{view}", args=args), data, follow=follow)

    def at(self, moment: Any) -> Any:
        return mock.patch("django.utils.timezone.now", return_value=moment)

    def trained(self) -> tuple[Any, Any]:
        """Upper A (bench press 3 x 6-8) and Lower A (back squat), with today's bench press sets done to failure."""
        bench = find_or_create_exercise("Bench press", "weighted")
        program = make_program()
        upper = make_workout(program, "Upper A", [(bench, [WORK_6_8] * 3)])
        lower = make_workout(program, "Lower A", [(find_or_create_exercise("Back squat", "weighted"), [WORK_6_8])])
        session = start_session(lifter(), upper, now=day(0))
        for session_set in SessionSet.objects.filter(session_exercise__session=session):
            log_set(session_set, 8, None, now=day(0), reps_in_reserve=0)
        session.finished_at = day(0) + timedelta(hours=1)
        session.save()
        return upper, lower

    # ---- the muscles page ----

    def test_without_muscles_the_page_points_to_the_catalogue(self) -> None:
        response = self.get("muscles")

        self.assertContains(response, "No exercise has muscles yet")
        self.assertContains(response, "No recent sets logged")
        self.assertNotContains(response, "muscle is estimated ready")
        self.assertEqual(len(response.context["rows"]), 15)

    def test_the_page_shows_the_map_recovery_this_weeks_sets_and_the_history(self) -> None:
        self.trained()

        with self.at(day(0) + timedelta(hours=2)):
            response = self.get("muscles")

        self.assertNotContains(response, "No exercise has muscles yet")
        areas = sum(len(areas) for areas in body_map.AREAS[body_map.MALE].values())  # nobody chose a figure yet
        self.assertContains(response, "<path", count=areas)  # every area of both figures, once
        self.assertContains(response, 'class="training-area training-level-4"')
        self.assertContains(response, "<title>Chest: estimated ready ")
        self.assertContains(response, "<title>Quads: no recent sets<")
        self.assertContains(response, 'class="training-area training-level-none"')
        recovering = [item["row"].muscle for item in response.context["recovering"]]
        self.assertEqual(recovering, ["front_delts", "triceps", "chest"])
        chest = next(item for item in response.context["rows"] if item["row"].muscle == "chest")
        self.assertEqual(chest["row"].this_week, 3)
        self.assertEqual(chest["cells"][-1], (3, 1))
        self.assertContains(response, "trained today")

    # ---- today ----

    def test_today_says_which_muscles_of_the_suggested_workout_are_recovering(self) -> None:
        upper, lower = self.trained()

        with self.at(day(1)):
            response = self.get("home")

        self.assertEqual(response.context["suggested"], lower)
        self.assertContains(response, "No recent sets logged for its muscles.")  # squats were never done
        self.assertContains(response, "3 muscles recovering")  # Upper A, among the others

        with self.at(day(1)):
            ExerciseMuscle.objects.filter(muscle="quads").update(muscle="chest", role="secondary")
            response = self.get("home")
        self.assertContains(response, "Recovering: chest")

    # ---- what the estimate doesn't cover ----

    def workout_of(self, *names: str) -> None:
        program = make_program()
        program.active = True
        program.save(update_fields=["active"])
        planned = [
            (find_or_create_exercise(n, "weighted") if n == "Bench press" else make_exercise(n), [WORK_6_8])
            for n in names
        ]
        make_workout(program, "Grip day", planned)

    def test_an_empty_log_says_nothing_is_ready_beside_an_active_one(self) -> None:
        self.trained()
        self.client.force_login(lifter("new"))

        response = self.get("muscles")

        self.assertContains(response, "No recent sets logged")
        self.assertNotContains(response, "muscle is estimated ready")
        self.assertContains(response, "<title>Chest: no recent sets<")

    def test_an_unmapped_exercise_is_named_and_linked_for_who_may_map_it(self) -> None:
        self.workout_of("Bench press", "Pinch plate walk")
        page = self.get("home")

        self.assertContains(page, "1 of 2 exercises mapped to muscles; not")
        self.assertContains(page, "Pinch plate walk</a>")
        self.assertContains(page, "No recent sets logged for its muscles.")
        reader = User.objects.create_user("reader")  # opens training, may not change the catalogue
        reader.user_permissions.add(Permission.objects.get(codename="open_training"))
        program = make_program(user=reader)
        make_workout(program, "Grip", [(Exercise.objects.get(name="Pinch plate walk"), [WORK_6_8])])
        Program.objects.filter(pk=program.pk).update(active=True)
        self.client.force_login(reader)
        page = self.get("home")
        self.assertContains(page, "not Pinch plate walk.")
        self.assertNotContains(page, "Pinch plate walk</a>")

    def test_only_unmapped_exercises_and_only_warm_ups_estimate_nothing(self) -> None:
        self.workout_of("Pinch plate walk")

        page = self.get("home")
        self.assertContains(page, "0 of 1 exercise mapped")
        self.assertNotContains(page, "estimated ready")

        session = start_session(lifter(), None, now=day(0))
        add_session_exercise(session, find_or_create_exercise("Bench press", "weighted"))
        warmup = SessionSet.objects.get(session_exercise__session=session)
        SessionSet.objects.filter(pk=warmup.pk).update(type=SetType.WARMUP, done_at=day(0), reps=8)
        with self.at(day(0) + timedelta(hours=1)):
            self.assertContains(self.get("muscles"), "No recent sets logged")

    def test_the_log_names_what_it_leaves_out(self) -> None:
        session = start_session(lifter(), None, now=day(0))
        for exercise in (make_exercise("Pinch plate walk"), find_or_create_exercise("Bench press", "weighted")):
            add_session_exercise(session, exercise)
        for session_set in SessionSet.objects.filter(session_exercise__session=session):
            log_set(session_set, 8, None, now=day(0))

        with self.at(day(0) + timedelta(hours=1)):
            response = self.get("muscles")

        self.assertContains(response, "Left out, no muscles known")
        self.assertContains(response, "1 recent set had no reps in reserve")

    # ---- the catalogue ----

    def test_the_catalogue_shows_and_edits_an_exercises_muscles(self) -> None:
        bench = find_or_create_exercise("Bench press", "weighted")
        snatch = make_exercise("Snatch")

        page = self.get("exercises")
        self.assertContains(page, "Chest; also front delts, triceps")
        self.assertContains(page, "no muscles yet")
        self.assertNotContains(page, "fill in suggested muscles")  # nothing to suggest for a snatch

        response = self.post(
            "exercise_muscles", snatch.pk, muscle_quads="primary", muscle_glutes="secondary", muscle_chest=""
        )
        self.assertRedirects(response, f"{reverse('training:exercises')}#exercise-{snatch.pk}")
        self.assertEqual(
            dict(snatch.muscles.values_list("muscle", "role")), {"quads": "primary", "glutes": "secondary"}
        )
        self.assertEqual(bench.muscles.count(), 3)

    def test_filling_in_suggestions_from_the_catalogue(self) -> None:
        self.post("exercise_new", name="Leg press", kind="weighted")  # gets its suggestion on creation
        squat = make_exercise("Back squat")  # made without one

        page = self.get("exercises")
        self.assertContains(page, "1 exercise has no muscles yet")
        response = self.post("exercise_muscles_fill", follow=True)

        self.assertContains(response, "Suggested muscles for 1 exercise")
        self.assertEqual(squat.muscles.filter(role="primary").count(), 2)
        self.assertEqual(ExerciseMuscle.objects.filter(exercise__name="Leg press").count(), 2)

    # ---- effort on a set ----

    def test_a_set_logs_reps_in_reserve_and_undo_clears_it(self) -> None:
        workout = make_workout(make_program(), "Upper A", [(make_exercise("Bench press"), [WORK_6_8])])
        session_set = SessionSet.objects.get(session_exercise__session=start_session(lifter(), workout, now=day(0)))

        failure = self.post("set_log", session_set.pk, reps="8", weight="60", reps_in_reserve="0")
        some = self.post("set_log", session_set.pk, reps="8", weight="60", reps_in_reserve="4")
        bad = self.post("set_log", session_set.pk, reps="8", weight="60", reps_in_reserve="9")

        self.assertContains(failure, "to failure")
        self.assertContains(some, "RIR 4+")
        self.assertContains(bad, "Reps in reserve is 0 to 4.")
        session_set.refresh_from_db()
        self.assertEqual(session_set.reps_in_reserve, 4)
        self.assertEqual(session_set.type, SetType.WORKING)

        self.post("set_unlog", session_set.pk)
        session_set.refresh_from_db()
        self.assertIsNone(session_set.reps_in_reserve)
        unsaid = self.post("set_log", session_set.pk, reps="8", weight="60", reps_in_reserve="")
        self.assertNotContains(unsaid, "training-set-effort")
