"""The recovery model on its own: plain values in and out, no database."""

import ast
import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest import TestCase
from zoneinfo import ZoneInfo

from training.models import Muscle
from training.services import body_map, recovery
from training.services.recovery import Dose

T0 = datetime(2026, 12, 14, 18, tzinfo=UTC)
AMSTERDAM = ZoneInfo("Europe/Amsterdam")


def chest(count: int, at: datetime = T0, sets: float = 1.0, effort: float = 1.0) -> list[Dose]:
    return [Dose("chest", at, sets, effort)] * count


def hours_to_ready(doses: list[Dose], muscle: str = "chest", now: datetime = T0) -> float:
    ready_at = recovery.state(muscle, doses, now).ready_at
    assert ready_at is not None
    return (ready_at - now).total_seconds() / 3600


class RecoveryIsPureTests(TestCase):
    def test_the_model_imports_neither_django_nor_the_models(self) -> None:
        tree = ast.parse(Path(recovery.__file__).read_text())
        names = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
        names += [("." * n.level) + (n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertEqual([n for n in names if n.startswith(("django", ".")) or "models" in n], [])

    def test_every_muscle_has_a_recovery_time_and_an_area_on_the_map(self) -> None:
        self.assertEqual(set(recovery.RECOVERY_HOURS), set(Muscle.values))
        for body, views in body_map.AREAS.items():
            with self.subTest(body=body):
                drawn = {m for areas in views.values() for m, _ in areas if m}
                self.assertEqual(drawn, set(Muscle.values))


class RecoveryTests(TestCase):
    def test_a_reference_session_takes_the_muscles_recovery_time(self) -> None:
        self.assertAlmostEqual(hours_to_ready(chest(6)), recovery.RECOVERY_HOURS["chest"], places=6)
        legs = [Dose("quads", T0, 1.0)] * 6
        self.assertAlmostEqual(hours_to_ready(legs, "quads"), 72, places=6)

    def test_fewer_sets_or_a_secondary_muscle_recover_sooner(self) -> None:
        tau = recovery.tau_hours("chest")
        self.assertAlmostEqual(hours_to_ready(chest(3)), tau * math.log(3))  # about 37 h
        self.assertAlmostEqual(hours_to_ready(chest(6, sets=recovery.SECONDARY)), tau * math.log(3))

    def test_sets_to_failure_recover_later_than_sets_with_reps_left(self) -> None:
        failure = hours_to_ready(chest(6, effort=recovery.effort(0)))
        easy = hours_to_ready(chest(6, effort=recovery.effort(3)))
        self.assertAlmostEqual(failure, recovery.tau_hours("chest") * math.log(12))  # about 83 h
        self.assertLess(easy, 60)
        self.assertGreater(failure - 60, 20)  # failure costs about a day more
        self.assertEqual(recovery.effort(None), recovery.effort(2))
        self.assertEqual(recovery.effort(9), recovery.effort(4))

    def test_sessions_in_a_row_add_up(self) -> None:
        second = T0 + timedelta(hours=24)
        tau = recovery.tau_hours("chest")
        left = 3 * math.exp(-24 / tau) + 3

        state = recovery.state("chest", chest(3) + chest(3, at=second), second)

        self.assertAlmostEqual(state.fatigue, left)
        self.assertGreater(hours_to_ready(chest(3) + chest(3, at=second), now=second), hours_to_ready(chest(3)))
        self.assertEqual(state.last_trained, second)

    def test_nothing_is_fatigued_before_it_is_trained_and_a_little_is_ready(self) -> None:
        before = recovery.state("chest", chest(6, at=T0 + timedelta(hours=1)), T0)
        one_set = recovery.state("chest", chest(1), T0)

        self.assertTrue(before.ready)
        self.assertIsNone(before.last_trained)
        self.assertTrue(one_set.ready)  # one set's worth is the threshold
        self.assertEqual(one_set.last_trained, T0)

    def test_the_shade_follows_the_time_left(self) -> None:
        doses = chest(6)
        ready_at = T0 + timedelta(hours=60)

        self.assertEqual(recovery.state("chest", doses, T0).level, 4)
        self.assertEqual(recovery.state("chest", doses, ready_at - timedelta(hours=29)).level, 2)
        self.assertEqual(recovery.state("chest", doses, ready_at - timedelta(hours=1)).level, 1)
        self.assertEqual(recovery.state("chest", doses, ready_at + timedelta(minutes=1)).level, 0)
        self.assertEqual(recovery.state("chest", chest(20), T0).level, 4)

    def test_doses_come_from_done_sets_and_the_exercises_muscles(self) -> None:
        muscles = {1: [("chest", True), ("triceps", False)]}

        doses = recovery.doses([(T0, 0, 1), (None, None, 1), (T0, None, 2)], muscles)

        self.assertEqual(doses, [Dose("chest", T0, 1.0, 2.0), Dose("triceps", T0, 0.5, 2.0)])


class WeeklySetsTests(TestCase):
    def test_weeks_are_local_and_start_on_monday_across_a_clock_change(self) -> None:
        # the clocks go back on Sunday 25 October 2026
        sunday_night = datetime(2026, 10, 25, 23, 30, tzinfo=AMSTERDAM)
        monday_morning = datetime(2026, 10, 26, 0, 30, tzinfo=AMSTERDAM)
        weeks = [date(2026, 10, 19), date(2026, 10, 26)]
        doses = [
            Dose("chest", sunday_night, 1.0),
            Dose("chest", monday_morning, 1.0, effort=2.0),  # effort doesn't change the count
            Dose("triceps", monday_morning, 0.5),
            Dose("chest", monday_morning + timedelta(weeks=1), 1.0),  # outside the weeks asked
        ]

        table = recovery.weekly_sets(doses, weeks, AMSTERDAM)

        self.assertEqual(table["chest"], {weeks[0]: 1.0, weeks[1]: 1.0})
        self.assertEqual(table["triceps"], {weeks[0]: 0.0, weeks[1]: 0.5})
        self.assertEqual(table["calves"], {weeks[0]: 0.0, weeks[1]: 0.0})
        self.assertEqual(recovery.week_start(sunday_night.astimezone(UTC), AMSTERDAM), weeks[0])
