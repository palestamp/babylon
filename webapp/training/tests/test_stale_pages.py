"""A page that is behind (another tab or device, a second tap) never erases or misfiles what was done."""

from decimal import Decimal
from typing import Any

from django.test import TestCase
from django.urls import reverse

from training.models import Exercise, SessionExercise, SessionSet
from training.services.planning import delete_exercise
from training.services.sessions import (
    Conflict,
    TrainingError,
    add_set,
    log_set,
    remove_set,
    set_skipped,
    start_session,
    summary,
    swap_exercise,
    unlog_set,
)

from .factories import WORK_6_8, day, lifter, make_exercise, make_program, make_workout


class Pages(TestCase):
    def setUp(self) -> None:
        self.client.force_login(lifter())
        self.bench = make_exercise("Bench press")
        self.workout = make_workout(make_program(), "Upper A", [(self.bench, [WORK_6_8])])
        self.session = start_session(lifter(), self.workout, now=day(0))
        self.item = self.session.exercises.get()
        self.planned_set = self.item.sets.get()

    def post(self, route: str, pk: int, **data: Any) -> Any:
        return self.client.post(reverse(f"training:{route}", args=[pk]), data)

    def typed(self, **more: Any) -> dict[str, Any]:
        return {"item": self.item.pk, "exercise": self.bench.pk, "weight": "60", "reps": "8"} | more


class StaleServiceTests(Pages):
    def test_a_set_logged_meanwhile_is_not_removed(self) -> None:
        stale = add_set(self.item)
        log_set(SessionSet.objects.get(pk=stale.pk), 5, Decimal("60"))

        with self.assertRaises(TrainingError):
            remove_set(stale)
        self.assertTrue(SessionSet.objects.filter(pk=stale.pk, done_at__isnull=False).exists())

    def test_a_removed_set_is_a_conflict(self) -> None:
        stale = add_set(self.item)
        remove_set(SessionSet.objects.get(pk=stale.pk))

        for change in (lambda: log_set(stale, 5, None), lambda: unlog_set(stale), lambda: remove_set(stale)):
            with self.assertRaises(Conflict):
                change()

    def test_skip_and_swap_see_a_set_logged_meanwhile(self) -> None:
        stale = SessionExercise.objects.get(pk=self.item.pk)
        log_set(self.planned_set, 8, Decimal("60"))
        other = make_exercise("Dumbbell press")

        for change in (lambda: set_skipped(stale, True), lambda: swap_exercise(stale, other)):
            with self.assertRaises(TrainingError):
                change()
        stale.refresh_from_db()
        self.assertEqual((stale.exercise, stale.skipped), (self.bench, False))


class StalePageTests(Pages):
    def card(self) -> str:
        return f"#session-exercise-{self.item.pk}"

    def test_a_log_after_a_swap_is_refused_and_keeps_what_was_typed(self) -> None:
        swap_exercise(self.item, make_exercise("Pull-up", Exercise.Kind.BODYWEIGHT))

        response = self.post("set_log", self.planned_set.pk, **self.typed())

        self.assertEqual(response.headers["HX-Retarget"], self.card())
        self.assertContains(response, "was swapped")
        self.assertContains(response, 'value="60"')
        self.planned_set.refresh_from_db()
        self.assertIsNone(self.planned_set.done_at)

    def test_a_set_that_is_gone_answers_with_the_card(self) -> None:
        extra = add_set(self.item)
        pk = extra.pk
        remove_set(extra)

        for route in ("set_log", "set_unlog", "set_remove"):
            with self.subTest(route):
                response = self.post(route, pk, **self.typed())

                self.assertContains(response, "has been removed")
        self.assertEqual(self.post("set_log", pk).status_code, 404)

    def test_someone_elses_card_is_not_shown_for_a_missing_set(self) -> None:
        self.client.force_login(lifter("other"))

        self.assertEqual(self.post("set_unlog", 999999, item=self.item.pk).status_code, 404)

    def test_a_refused_swap_adds_nothing_to_the_catalogue(self) -> None:
        log_set(self.planned_set, 8, Decimal("60"))

        response = self.post("session_exercise_swap", self.item.pk, name="Pull-up", kind="bodyweight")

        self.assertContains(response, "Some sets are done")
        self.assertFalse(Exercise.objects.filter(name="Pull-up").exists())


class OriginTests(Pages):
    def test_deleting_the_plan_row_leaves_the_summary_as_it_was(self) -> None:
        swap_exercise(self.item, make_exercise("Dumbbell press"))
        before = summary(self.session)

        self.workout.delete()

        self.session.refresh_from_db()
        self.assertEqual(summary(self.session), before)
        self.assertEqual((before.added, before.swapped), ([], [("Bench press", "Dumbbell press")]))
        with self.assertRaises(TrainingError):
            delete_exercise(self.bench)

    def test_an_unknown_origin_claims_nothing(self) -> None:
        SessionExercise.objects.update(original=None, planned=None)

        result = summary(self.session)

        self.assertEqual((result.added, result.swapped), ([], []))


class KindTests(Pages):
    def change_kind(self) -> Exercise:
        self.post("exercise_edit", self.bench.pk, name="Bench press", kind="bodyweight")
        self.bench.refresh_from_db()
        return self.bench

    def test_a_kind_stays_once_a_set_is_logged(self) -> None:
        log_set(self.planned_set, 8, Decimal("60"))

        self.assertEqual(self.change_kind().kind, Exercise.Kind.WEIGHTED)

    def test_a_kind_changes_while_nothing_is_logged(self) -> None:
        self.assertEqual(self.change_kind().kind, Exercise.Kind.BODYWEIGHT)
