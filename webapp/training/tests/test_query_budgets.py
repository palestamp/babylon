"""Query-count budgets of the training pages: constant however much data there is.

Each test grows the data and asserts the query count does not change (so any per-row lazy load fails), and
asserts a ceiling that is documented next to the test. When a budget fails after a legitimate change, raise the
ceiling and say why.
"""

from django.contrib.auth import get_user_model
from django.urls import reverse

from training.models import Exercise, PlannedExercise, PlannedSet, Program, SetType, Workout
from training.services.sessions import finish_session, start_session
from webapp.harness import QueryBudgetCase

from .factories import day


class TrainingData(QueryBudgetCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.program = Program.objects.create(name="Upper/Lower", active=True)
        self.workout = Workout.objects.create(program=self.program, position=1, name="Upper A")
        self.n = 0

    def grow(self, count: int) -> None:
        """Per round: a program with a workout, an exercise planned (two sets) in the main workout and in the new
        one, and a finished session that used it."""
        for _ in range(count):
            self.n += 1
            program = Program.objects.create(name=f"Program {self.n}")
            other = Workout.objects.create(program=program, position=1, name=f"Workout {self.n}")
            exercise = Exercise.objects.create(name=f"Exercise {self.n}", archived=self.n % 3 == 0)
            for workout in (self.workout, other):
                planned = PlannedExercise.objects.create(
                    workout=workout, position=workout.exercises.count() + 1, exercise=exercise
                )
                PlannedSet.objects.bulk_create(
                    PlannedSet(planned_exercise=planned, position=p, type=SetType.WORKING, reps_min=5, reps_max=8)
                    for p in (1, 2)
                )
            session = start_session(other, now=day(self.n))
            finish_session(session, now=day(self.n))


class TrainingPageBudgets(TrainingData):
    def test_plan(self) -> None:
        self.grow(1)
        # session + user, programs, their workouts, the workouts' planned exercises with exercise names
        self.assert_budget(lambda: self.client.get(reverse("training:plan")), 5)

    def test_workout_editor(self) -> None:
        self.grow(1)
        # session + user, the workout with its program, planned exercises with exercise, their sets, catalogue names
        self.assert_budget(lambda: self.client.get(reverse("training:workout", args=[self.workout.pk])), 6)

    def test_exercises(self) -> None:
        self.grow(1)
        # session + user, exercises with their usage
        self.assert_budget(lambda: self.client.get(reverse("training:exercises")), 3)
