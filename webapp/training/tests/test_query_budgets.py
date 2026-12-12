"""Query-count budgets of the training pages: constant however much data there is.

Each test grows the data and asserts the query count does not change (so any per-row lazy load fails), and
asserts a ceiling that is documented next to the test. When a budget fails after a legitimate change, raise the
ceiling and say why.
"""

from django.contrib.auth import get_user_model
from django.urls import reverse

from training.models import (
    Exercise,
    ExerciseMuscle,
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
from webapp.harness import QueryBudgetCase

from .factories import day


class TrainingData(QueryBudgetCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.program = Program.objects.create(name="Upper/Lower", active=True)
        self.workout = Workout.objects.create(program=self.program, position=1, name="Upper A")
        self.target = start_session(self.workout, now=day(100))  # the session page measured: after all the others
        finish_session(self.target, now=day(100))
        self.n = 0

    def grow(self, count: int) -> None:
        """Per round: a program with a workout, an exercise planned (two sets) in the main workout and in the new
        one, a finished session that used it with one set done, and the exercise in the measured session."""
        for _ in range(count):
            self.n += 1
            program = Program.objects.create(name=f"Program {self.n}")
            other = Workout.objects.create(program=program, position=1, name=f"Workout {self.n}")
            exercise = Exercise.objects.create(name=f"Exercise {self.n}", archived=self.n % 3 == 0)
            ExerciseMuscle.objects.create(exercise=exercise, muscle=Muscle.values[self.n % len(Muscle.values)])
            for workout in (self.workout, other):
                planned = PlannedExercise.objects.create(
                    workout=workout, position=workout.exercises.count() + 1, exercise=exercise
                )
                PlannedSet.objects.bulk_create(
                    PlannedSet(planned_exercise=planned, position=p, type=SetType.WORKING, reps_min=5, reps_max=8)
                    for p in (1, 2)
                )
            session = start_session(other, now=day(self.n))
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
        # session + user, programs, their workouts, the workouts' planned exercises with exercise names, muscles
        # (working sets per workout and exercise, every exercise's muscles)
        self.assert_budget(lambda: self.client.get(reverse("training:plan")), 7)

    def test_workout_editor(self) -> None:
        self.grow(1)
        # session + user, the workout with its program, planned exercises with exercise, their sets, catalogue names,
        # muscles (its working sets per exercise, every exercise's muscles)
        self.assert_budget(lambda: self.client.get(reverse("training:workout", args=[self.workout.pk])), 8)

    def test_workout_muscles(self) -> None:
        self.grow(1)
        # session + user, the workout, its working sets per exercise, every exercise's muscles
        self.assert_budget(lambda: self.client.get(reverse("training:workout_muscles", args=[self.workout.pk])), 5)

    def test_exercises(self) -> None:
        self.grow(1)
        # session + user, exercises with their usage, their muscles
        self.assert_budget(lambda: self.client.get(reverse("training:exercises")), 4)

    def test_today(self) -> None:
        self.grow(1)
        # session + user, the open session, recent sessions with their done sets, the active program, its workouts,
        # their planned exercises with names, the latest finished session of the program (rotation), readiness
        # (every exercise's muscles, the sets done in the recovery window)
        self.assert_budget(lambda: self.client.get(reverse("training:home")), 10)

    def test_session_page(self) -> None:
        self.grow(1)
        # session + user, the session, last time (3), its exercises with exercise / planned exercise, their sets,
        # catalogue names, the summary (2)
        self.assert_budget(lambda: self.client.get(reverse("training:session", args=[self.target.pk])), 11)

    def test_muscles(self) -> None:
        self.grow(1)
        # session + user, every exercise's muscles, the sets done in the window
        self.assert_budget(lambda: self.client.get(reverse("training:muscles")), 4)
