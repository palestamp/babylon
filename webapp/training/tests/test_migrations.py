"""Migrations of what people logged."""

from typing import Any
from uuid import uuid4

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from training.models import Exercise, Load, Meal, SessionExercise

from .factories import day


class MigrationCase(TransactionTestCase):
    before: str

    def setUp(self) -> None:
        super().setUp()
        executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate)
        state = [("training", self.before)]
        executor.migrate(state)
        self.old = executor.loader.project_state(state).apps
        self.user = self.old.get_model("auth", "User").objects.create(username="lifter")

    def create(self, model: str, **fields: Any) -> Any:
        return self.old.get_model("training", model).objects.create(**fields)

    def migrate(self) -> None:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())


class CarbsAndFatTests(MigrationCase):
    before = "0013_meal_recording"

    def test_a_meal_from_before_keeps_its_numbers_and_has_unknown_carbs_and_fat(self) -> None:
        pk = self.create("Meal", user=self.user, event=uuid4(), kcal=300, protein=20, source="estimate").pk

        self.migrate()

        self.assertEqual(Meal.objects.get(pk=pk).counted, (300, 20, None, None))


class LoadTests(MigrationCase):
    before = "0014_meal_carbs_and_fat"

    def test_logged_weights_keep_their_meaning(self) -> None:
        session = self.create("WorkoutSession", user=self.user, started_at=day(0))
        logged = {}
        for position, kind in enumerate(("weighted", "bodyweight"), start=1):
            exercise = self.create("Exercise", name=kind, kind=kind)
            logged[kind] = self.create("SessionExercise", session=session, exercise=exercise, position=position).pk

        self.migrate()

        for kind, load in (("weighted", ""), ("bodyweight", Load.ADDED)):
            with self.subTest(kind):
                self.assertEqual(SessionExercise.objects.get(pk=logged[kind]).load, load)
                self.assertEqual(Exercise.objects.get(name=kind).load, load)
