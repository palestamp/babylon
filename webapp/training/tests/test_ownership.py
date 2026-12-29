"""Each person's plan and log are theirs alone: someone else's rows are never found (404), never listed and never
feed "last time" or the muscle load. The exercise catalogue is shared."""

from decimal import Decimal
from typing import Any

from django.apps import apps
from django.test import TestCase
from django.urls import URLPattern, reverse

from training import urls
from training.models import (
    CheckIn,
    CheckInPhoto,
    Exercise,
    ExerciseMuscle,
    Owned,
    Program,
    SessionSet,
    Workout,
    WorkoutSession,
)
from training.services import muscle_load, muscles, planning
from training.services.last_time import last_sets
from training.services.sessions import TrainingError, finish_session, log_set, start_session

from .factories import WORK_6_8, day, lifter, make_exercise, make_program, make_workout

SHARED = {Exercise, ExerciseMuscle}  # the catalogue


class Two(TestCase):
    """Her plan and an open session with a done squat set; I am signed in."""

    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.squat = make_exercise("Back squat")
        muscles.set_muscles(self.squat, ["quads"], ["glutes"])
        self.me, self.her = lifter(), lifter("her")
        self.her_program = make_program("Her program", user=self.her)
        self.her_workout = make_workout(self.her_program, "Her day", [(self.squat, [WORK_6_8])])
        self.her_session = start_session(self.her, self.her_workout, now=day(0))
        self.her_item = self.her_session.exercises.get()
        self.her_set = self.her_item.sets.get()
        log_set(self.her_set, 5, Decimal("100"), now=day(0))
        self.client.force_login(self.me)

    def snapshot(self) -> list[Any]:
        """Everything of hers, to see that nothing I do changes it."""
        return [
            list(Program.objects.of(self.her).values_list("pk", "name", "active")),
            list(Workout.objects.of(self.her).values_list("pk", "name", "note", "position")),
            list(WorkoutSession.objects.of(self.her).values_list("pk", "finished_at", "note")),
            list(CheckIn.objects.of(self.her).values_list("pk", "day", "weight", "photos__jpeg")),
            list(SessionSet.objects.of(self.her).values_list("pk", "reps", "weight", "done_at")),
            self.her_item.exercise_id,
        ]


class SomeoneElsesRowsTests(Two):
    # the row each route's pk names, by the route's first segment (the catalogue's exercises are shared)
    OWNED_ROUTES = {
        "sessions": "her_session",
        "session-exercises": "her_item",
        "sets": "her_set",
        "programs": "her_program",
        "workouts": "her_workout",
        "planned": "her_planned",
        "measurements": "her_check_in",
        "body-photos": "her_photo",
    }

    def test_every_route_to_one_of_her_rows_is_not_found(self) -> None:
        self.her_planned = self.her_workout.exercises.get()
        self.her_check_in = CheckIn.objects.create(user=self.her, day=day(0).date(), weight=60)
        self.her_photo = CheckInPhoto.objects.create(check_in=self.her_check_in, view="front", jpeg=b"her")
        before = self.snapshot()
        routes = [p for p in urls.urlpatterns if isinstance(p, URLPattern) and "<int:pk>" in str(p.pattern)]
        checked = set()
        for route in routes:
            segment = str(route.pattern).split("/")[0]
            if segment == "exercises":
                continue
            row = getattr(self, self.OWNED_ROUTES[segment])
            url = reverse(f"training:{route.name}", args=[row.pk])
            for method in ("get", "post"):
                with self.subTest(route=route.name, method=method):
                    status = getattr(self.client, method)(url, {"name": "Mine", "direction": "up"}).status_code
                    self.assertIn(status, (404, 405))
            checked.add(segment)

        self.assertEqual(checked, set(self.OWNED_ROUTES))
        self.assertEqual(self.snapshot(), before)

    def test_starting_a_session_from_her_workout_is_not_found(self) -> None:
        response = self.client.post(reverse("training:session_start"), {"workout": self.her_workout.pk})

        self.assertEqual(response.status_code, 404)
        self.assertFalse(WorkoutSession.objects.of(self.me).exists())

    def test_my_pages_list_none_of_hers(self) -> None:
        mine = make_program("My program", user=self.me)
        make_workout(mine, "My day", [(self.squat, [WORK_6_8])])

        for page in ("home", "plan", "muscles"):
            with self.subTest(page=page):
                response = self.client.get(reverse(f"training:{page}"))
                self.assertNotContains(response, "Her program")
                self.assertNotContains(response, "Her day")
                self.assertNotContains(response, reverse("training:session", args=[self.her_session.pk]))
        self.assertContains(self.client.get(reverse("training:plan")), "My program")

    def test_my_stats_have_nothing_of_hers(self) -> None:
        self.assertContains(self.client.get(reverse("training:stats")), "Nothing to add up yet")

    def test_the_catalogue_is_shared_but_counts_my_workouts(self) -> None:
        response = self.client.get(reverse("training:exercises"))

        self.assertContains(response, "Back squat")
        self.assertContains(response, "in no workout")
        # she uses it, so nobody may delete it
        self.assertNotContains(response, reverse("training:exercise_delete", args=[self.squat.pk]))
        with self.assertRaises(TrainingError):
            planning.delete_exercise(self.squat)


class SomeoneElsesLogTests(Two):
    def test_last_time_comes_from_my_own_log_only(self) -> None:
        finish_session(self.her_session, now=day(0))
        mine = make_workout(make_program("My program", user=self.me), "My day", [(self.squat, [WORK_6_8])])

        session = start_session(self.me, mine, now=day(1))

        self.assertEqual(last_sets(session), {})

    def test_the_muscle_load_is_my_own(self) -> None:
        quads = {row.muscle: row.this_week for row in muscle_load.overview(self.me, now=day(1)).rows}["quads"]
        hers = {row.muscle: row.this_week for row in muscle_load.overview(self.her, now=day(1)).rows}["quads"]

        self.assertEqual((quads, hers), (0, 1))

    def test_each_of_us_has_one_open_session(self) -> None:
        mine = start_session(self.me, None, now=day(1))

        self.assertEqual(mine.user, self.me)
        with self.assertRaises(TrainingError):
            start_session(self.her, None, now=day(1))

    def test_a_session_cannot_start_from_her_workout(self) -> None:
        with self.assertRaises(TrainingError):
            start_session(self.me, self.her_workout, now=day(1))


class ActiveProgramTests(Two):
    def test_each_of_us_runs_our_own_program(self) -> None:
        first = planning.create_program(self.me, "Mine")
        second = planning.create_program(self.me, "Mine too")

        planning.activate_program(second)

        first.refresh_from_db()
        self.assertTrue(first.user == self.me and not first.active)
        self.assertTrue(Program.objects.get(pk=self.her_program.pk).active)
        self.assertEqual(list(Program.objects.filter(active=True).order_by("pk")), [self.her_program, second])


class ModelTests(TestCase):
    def test_every_model_is_shared_or_owned(self) -> None:
        """A new model must say whose it is, or `.of(user)` couldn't keep people apart."""
        person = lifter()
        for model in apps.get_app_config("training").get_models():
            with self.subTest(model=model.__name__):
                if model in SHARED:
                    continue
                self.assertTrue(issubclass(model, Owned), f"{model.__name__} is neither shared nor Owned")
                assert issubclass(model, Owned)
                rows = model._default_manager.filter(**{model.OWNER: person})  # its OWNER path leads to a user
                self.assertEqual(list(rows), [])
                self.assertTrue(hasattr(model._default_manager.all(), "of"))
