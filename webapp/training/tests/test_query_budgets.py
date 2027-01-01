"""Query-count budgets of the training pages: constant however much data there is.

Each test grows the data and asserts the query count does not change (so any per-row lazy load fails), and
asserts a ceiling that is documented next to the test. When a budget fails after a legitimate change, raise the
ceiling and say why.
"""

import json
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from uuid import uuid4

from django.contrib.auth.models import User
from django.http.response import HttpResponseBase
from django.urls import reverse
from django.utils import timezone

from training.models import (
    CheckIn,
    CheckInMeasure,
    CheckInPhoto,
    Exercise,
    ExerciseMuscle,
    Meal,
    MealEstimate,
    Muscle,
    PlannedExercise,
    PlannedSet,
    Program,
    SessionExercise,
    SessionSet,
    SetType,
    Workout,
)
from training.services.sessions import finish_session, start_session
from webapp.harness import MCP_URL, QueryBudgetCase, api_token

from .factories import day, lifter, make_exercise, train


class TrainingData(QueryBudgetCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(lifter())
        self.program = Program.objects.create(user=lifter(), name="Upper/Lower", active=True)
        self.workout = Workout.objects.create(program=self.program, position=1, name="Upper A")
        # the session page measured: after all the others
        self.target = start_session(lifter(), self.workout, now=day(100))
        finish_session(self.target, now=day(100))
        self.n = 0

    def grow(self, count: int) -> None:
        """Per round: a program with a workout, an exercise planned (two sets) in the main workout and in the new
        one, a finished session that used it with one set done, and the exercise in the measured session; and the
        same of someone else's (a program, a workout and a finished session), which no page of mine may read."""
        for _ in range(count):
            self.n += 1
            program = Program.objects.create(user=lifter(), name=f"Program {self.n}")
            other = Workout.objects.create(program=program, position=1, name=f"Workout {self.n}")
            hers = Workout.objects.create(
                program=Program.objects.create(user=lifter("her"), name=f"Hers {self.n}"), position=1, name="Hers"
            )
            exercise = Exercise.objects.create(name=f"Exercise {self.n}", archived=self.n % 3 == 0)
            ExerciseMuscle.objects.create(exercise=exercise, muscle=Muscle.values[self.n % len(Muscle.values)])
            for workout in (self.workout, other, hers):
                planned = PlannedExercise.objects.create(
                    workout=workout, position=workout.exercises.count() + 1, exercise=exercise
                )
                PlannedSet.objects.bulk_create(
                    PlannedSet(planned_exercise=planned, position=p, type=SetType.WORKING, reps_min=5, reps_max=8)
                    for p in (1, 2)
                )
            for person, workout in ((lifter(), other), (lifter("her"), hers)):
                session = start_session(person, workout, now=day(self.n))
                SessionSet.objects.filter(session_exercise__session=session, position=1).update(
                    reps=8, weight=60, done_at=day(self.n)
                )
                finish_session(session, now=day(self.n))
            item = SessionExercise.objects.create(session=self.target, position=self.n, exercise=exercise)
            SessionSet.objects.bulk_create(
                SessionSet(
                    session_exercise=item, position=p, reps=8 if p == 1 else None, done_at=day(100) if p == 1 else None
                )
                for p in (1, 2)
            )


class TrainingPageBudgets(TrainingData):
    def test_plan(self) -> None:
        self.grow(1)
        # session + user + its permissions (2: own, groups'), programs, their workouts, the workouts' planned exercises with exercise names, muscles
        # (working sets per workout and exercise, every exercise's muscles), the figure the maps draw
        self.assert_budget(lambda: self.client.get(reverse("training:plan")), 10)

    def test_workout_editor(self) -> None:
        self.grow(1)
        # session + user + its permissions (2: own, groups'), the workout with its program, planned exercises with exercise, their sets, catalogue names,
        # muscles (its working sets per exercise, every exercise's muscles), the figure the map draws
        self.assert_budget(lambda: self.client.get(reverse("training:workout", args=[self.workout.pk])), 11)

    def test_workout_muscles(self) -> None:
        self.grow(1)
        # session + user + its permissions (2: own, groups'), the workout, its working sets per exercise, every exercise's muscles, the figure
        self.assert_budget(lambda: self.client.get(reverse("training:workout_muscles", args=[self.workout.pk])), 8)

    def test_exercises(self) -> None:
        self.grow(1)
        # session + user + its permissions (2: own, groups'), exercises with their usage, their muscles
        self.assert_budget(lambda: self.client.get(reverse("training:exercises")), 6)

    def test_exercise_editors(self) -> None:
        self.grow(1)
        pk = Exercise.objects.values_list("pk", flat=True)[0]
        for name, budget in (("exercise_edit", 5), ("exercise_muscles", 6)):
            with self.subTest(name):
                # session + user + its permissions (2), the exercise, and for the muscles their rows
                url = reverse(f"training:{name}", args=[pk])
                self.assert_budget(partial(self.client.get, url), budget)

    def test_today(self) -> None:
        self.grow(1)
        # session + user + its permissions (2: own, groups'), the open session, recent sessions with their done sets, the active program, its workouts,
        # their planned exercises with names, the latest finished session of the program (rotation), readiness
        # (every exercise's muscles, the sets done in the recovery window), the open session's next set
        self.assert_budget(lambda: self.client.get(reverse("training:home")), 13)

    def test_history(self) -> None:
        self.grow(2)
        # session + user + its permissions (2), the logged exercises, the sessions
        self.assert_budget(lambda: self.client.get(reverse("training:sessions")), 6)
        planned = self.workout.exercises.first()
        assert planned is not None
        # session + user + its permissions (2), the exercise, the visits, their sets
        url = reverse("training:exercise_history", args=[planned.exercise_id])
        self.assert_budget(lambda: self.client.get(url), 7)

    def test_session_page(self) -> None:
        self.grow(1)
        # session + user + its permissions (2: own, groups'), the session, last time (3), its exercises with exercise / planned exercise, their sets,
        # catalogue names, the summary (2)
        self.assert_budget(lambda: self.client.get(reverse("training:session", args=[self.target.pk])), 13)

    def test_muscles(self) -> None:
        self.grow(1)
        # session + user + its permissions (2: own, groups'), every exercise's muscles, the sets done in the window, the figure the map draws
        self.assert_budget(lambda: self.client.get(reverse("training:muscles")), 7)


class MealBudgets(QueryBudgetCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(lifter())

    def grow(self, count: int) -> None:
        """Per round: a meal of today, one logged today but eaten long ago, and an estimate of each."""
        for eaten in [timezone.now(), day(-100)] * count:
            meal = Meal.objects.create(user=lifter(), event=uuid4(), note="Egg", jpeg=b"photo", eaten=eaten)
            MealEstimate.objects.create(user=lifter(), meal=meal, requested_at=timezone.now())

    def test_meals(self) -> None:
        self.grow(1)
        # session + user + its permissions (2: own, groups'), the key, the day's meals, which have photos, the ones
        # logged that day but eaten on another, the latest ones to repeat
        self.assert_budget(lambda: self.client.get(reverse("training:meals")), 9)

    def test_spending_in_the_admin(self) -> None:
        self.grow(1)
        self.client.force_login(User.objects.create_superuser("owner"))
        # session + user, the days, the list and its counts (2), the filter's people, the date drill-down (its range, its
        # dates)
        self.assert_budget(lambda: self.client.get(reverse("admin:training_mealestimate_changelist")), 10)


class BodyBudgets(QueryBudgetCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(lifter())
        self.n = 0

    def grow(self, count: int) -> None:
        for _ in range(count):
            self.n += 1
            entry = CheckIn.objects.create(user=lifter(), day=day(0).date() - timedelta(days=self.n), weight=80)
            CheckInMeasure.objects.create(check_in=entry, part="waist", cm=80)
            CheckInPhoto.objects.create(check_in=entry, view="front", jpeg=b"photo")

    def test_measurements(self) -> None:
        self.grow(1)
        # session + user + its permissions (2: own, groups'), the check-ins, their measurements, their photos
        self.assert_budget(lambda: self.client.get(reverse("training:measurements")), 7)

    def test_a_new_check_in(self) -> None:
        self.grow(1)
        # as above without the photos: the hints come from the latest check-ins; then today's own check-in with its
        # measurements and photos
        self.assert_budget(lambda: self.client.get(reverse("training:measurements_new")), 9)


class StatsBudgets(QueryBudgetCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(lifter())
        self.n = 0

    def grow(self, count: int) -> None:
        for _ in range(count):
            self.n += 1
            when = timezone.localtime() - timedelta(days=self.n)  # local, or two fall on the day the clock goes back
            train(None, when, {make_exercise(f"Lift {self.n}"): [(8, "80")]}, user=lifter())
            Meal.objects.create(user=lifter(), event=uuid4(), eaten=when, kcal=500, protein=30)
            entry = CheckIn.objects.create(user=lifter(), day=timezone.localdate(when), weight=80)
            CheckInMeasure.objects.create(check_in=entry, part="waist", cm=80)
            CheckInPhoto.objects.create(check_in=entry, view="front", jpeg=b"photo")

    def test_stats(self) -> None:
        self.grow(2)
        # session + user + its permissions (2), the first visit, the sets, the meals, the check-ins with their
        # measurements and photos
        self.assert_budget(lambda: self.client.get(reverse("training:stats")), 10)


class TrainingMcpQueryBudgets(TrainingData):
    """The read tools: the token check and the caller's permissions, then the plan or the catalogue."""

    def tool(self, name: str, **arguments: object) -> Callable[[], HttpResponseBase]:
        key = api_token(lifter())

        def post() -> HttpResponseBase:
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
            response = self.client.post(
                MCP_URL, json.dumps(body), content_type="application/json", HTTP_AUTHORIZATION=f"Token {key}"
            )
            self.assertFalse(response.json()["result"]["isError"], response.json())
            return response

        return post

    def test_plan(self) -> None:
        self.grow(1)
        # the token and its user, its permissions (2: own, groups'), programs, their workouts, planned exercises
        # with their exercise, their sets, the rotation's latest finished session
        self.assert_budget(self.tool("training_plan"), 9)

    def test_exercises(self) -> None:
        self.grow(1)
        # the token and its user, its permissions (2: own, groups'), exercises with my usage, every muscle row
        self.assert_budget(self.tool("training_exercises", include_archived=True), 6)
