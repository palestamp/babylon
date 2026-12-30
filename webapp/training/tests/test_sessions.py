from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.test import TestCase

from training.models import PlannedExercise, PlannedSet, SessionExercise, SessionSet, SetType, Workout, WorkoutSession
from training.services.sessions import (
    TrainingError,
    add_session_exercise,
    add_set,
    delete_session,
    finish_session,
    log_set,
    open_session,
    remove_set,
    set_skipped,
    start_session,
    summary,
    swap_exercise,
    unlog_set,
)

from .factories import WARMUP_10, WORK_6_8, add_exercise, day, do, lifter, make_exercise, make_program, make_workout


def plan_of(workout: Workout) -> list[Any]:
    """Everything the plan holds, to check a session left it alone."""
    return [
        list(Workout.objects.filter(pk=workout.pk).values()),
        list(PlannedExercise.objects.filter(workout=workout).values()),
        list(PlannedSet.objects.filter(planned_exercise__workout=workout).values()),
    ]


class StartSessionTests(TestCase):
    def setUp(self) -> None:
        self.bench = make_exercise("Bench press")
        self.row = make_exercise("Barbell row")
        self.workout = make_workout(
            make_program(), "Upper A", [(self.bench, [WARMUP_10, WORK_6_8, WORK_6_8]), (self.row, [WORK_6_8])]
        )

    def test_starting_from_a_workout_copies_its_exercises_and_sets(self) -> None:
        session = start_session(lifter(), self.workout, now=day(0))

        self.assertEqual(session.title, "Upper A")
        self.assertEqual(session.workout, self.workout)
        self.assertIsNone(session.finished_at)
        exercises = list(session.exercises.all())
        self.assertEqual(
            [(e.position, e.exercise) for e in exercises],
            [(1, self.bench), (2, self.row)],
        )
        self.assertEqual([e.planned for e in exercises], list(PlannedExercise.objects.filter(workout=self.workout)))
        sets = SessionSet.objects.filter(session_exercise__session=session)
        self.assertEqual(
            [(s.session_exercise.exercise, s.position, s.type, s.target_reps_min, s.target_reps_max) for s in sets],
            [
                (self.bench, 1, SetType.WARMUP, 10, 10),
                (self.bench, 2, SetType.WORKING, 6, 8),
                (self.bench, 3, SetType.WORKING, 6, 8),
                (self.row, 1, SetType.WORKING, 6, 8),
            ],
        )
        self.assertTrue(all(s.reps is None and s.weight is None and s.done_at is None for s in sets))

    def test_a_free_session_starts_empty(self) -> None:
        session = start_session(lifter(), None, now=day(0))

        self.assertEqual(session.title, "")
        self.assertIsNone(session.workout)
        self.assertFalse(session.exercises.exists())

    def test_only_one_session_is_open_at_a_time(self) -> None:
        session = start_session(lifter(), self.workout, now=day(0))

        with self.assertRaisesMessage(TrainingError, "already open"):
            start_session(lifter(), None, now=day(0))
        self.assertEqual(open_session(lifter()), session)

        finish_session(session, now=day(0))
        self.assertIsNone(open_session(lifter()))
        start_session(lifter(), None, now=day(1))

    def test_finishing_keeps_undone_sets_and_refuses_twice(self) -> None:
        session = start_session(lifter(), self.workout, now=day(0))

        finish_session(session, now=day(-1))  # a clock behind the start finishes at the start

        self.assertEqual(session.finished_at, day(0))
        self.assertEqual(SessionSet.objects.filter(session_exercise__session=session, done_at__isnull=True).count(), 4)
        with self.assertRaisesMessage(TrainingError, "already finished"):
            finish_session(session, now=day(0))


class DeviationTests(TestCase):
    """What happens in the gym changes the session only."""

    def setUp(self) -> None:
        self.bench = make_exercise("Bench press")
        self.row = make_exercise("Barbell row")
        self.workout = make_workout(
            make_program(), "Upper A", [(self.bench, [WORK_6_8, WORK_6_8]), (self.row, [WORK_6_8])]
        )
        self.plan = plan_of(self.workout)
        self.session = start_session(lifter(), self.workout, now=day(0))

    def test_adding_skipping_swapping_and_extra_sets_leave_the_plan_alone(self) -> None:
        bench, row = self.session.exercises.all()
        dumbbell = make_exercise("Dumbbell press")
        bench.exercise = dumbbell  # the bench is taken
        bench.save()
        row.skipped = True
        row.save()
        face_pull = add_exercise(self.session, make_exercise("Face pull"), sets=3)
        extra = SessionSet.objects.create(session_exercise=bench, position=3)
        for session_set in bench.sets.all():
            do(session_set, 8, "30")
        finish_session(self.session, now=day(0))

        self.assertEqual(plan_of(self.workout), self.plan)
        self.assertIsNone(face_pull.planned)
        self.assertEqual(bench.planned, PlannedExercise.objects.get(workout=self.workout, exercise=self.bench))
        self.assertEqual((extra.target_reps_min, extra.target_reps_max), (None, None))

    def test_editing_the_plan_after_the_start_does_not_reach_the_session(self) -> None:
        PlannedSet.objects.filter(planned_exercise__workout=self.workout).update(reps_min=3, reps_max=5)
        PlannedExercise.objects.create(workout=self.workout, position=3, exercise=make_exercise("Curl"))
        self.workout.name = "Upper A (heavy)"
        self.workout.save()

        self.assertEqual(self.session.exercises.count(), 2)
        self.assertEqual(
            set(
                SessionSet.objects.filter(session_exercise__session=self.session).values_list(
                    "target_reps_min", "target_reps_max"
                )
            ),
            {(6, 8)},
        )
        self.session.refresh_from_db()
        self.assertEqual(self.session.title, "Upper A")

    def test_deleting_the_workout_keeps_the_session_as_it_was(self) -> None:
        first = SessionSet.objects.get(session_exercise__session=self.session, session_exercise__position=1, position=1)
        do(first, 8, "60")
        finish_session(self.session, now=day(0))

        self.workout.delete()

        self.session.refresh_from_db()
        self.assertIsNone(self.session.workout)
        self.assertEqual(self.session.title, "Upper A")
        self.assertEqual(
            [(e.exercise, e.planned) for e in SessionExercise.objects.filter(session=self.session)],
            [(self.bench, None), (self.row, None)],
        )
        self.assertEqual(SessionSet.objects.filter(session_exercise__session=self.session).count(), 3)
        self.assertEqual(
            SessionSet.objects.filter(session_exercise__session=self.session, done_at__isnull=False).count(), 1
        )


class LoggingTests(TestCase):
    """Logging and deviating, on an open or a finished session."""

    def setUp(self) -> None:
        self.bench = make_exercise("Bench press")
        self.row = make_exercise("Barbell row")
        self.workout = make_workout(
            make_program(), "Upper A", [(self.bench, [WARMUP_10, WORK_6_8]), (self.row, [WORK_6_8])]
        )
        self.plan = plan_of(self.workout)
        self.session = start_session(lifter(), self.workout, now=day(0))
        self.bench_copy, self.row_copy = self.session.exercises.all()

    def first_set(self, item: SessionExercise) -> SessionSet:
        return item.sets.get(position=1)

    def test_logging_records_reps_weight_and_when_and_correcting_keeps_when(self) -> None:
        session_set = self.first_set(self.bench_copy)

        log_set(session_set, 10, Decimal("40"), now=day(0) + timedelta(minutes=5))
        log_set(session_set, 12, Decimal("42.5"), now=day(0) + timedelta(minutes=9))

        session_set.refresh_from_db()
        self.assertEqual((session_set.reps, session_set.weight), (12, Decimal("42.5")))
        self.assertEqual(session_set.done_at, day(0) + timedelta(minutes=5))
        self.assertEqual(plan_of(self.workout), self.plan)

    def test_undo_clears_the_set(self) -> None:
        session_set = self.first_set(self.bench_copy)
        log_set(session_set, 10, Decimal("40"))

        unlog_set(session_set)

        session_set.refresh_from_db()
        self.assertEqual((session_set.reps, session_set.weight, session_set.done_at), (None, None, None))

    def test_an_added_set_copies_the_last_type_and_has_no_target(self) -> None:
        added = add_set(self.bench_copy)

        self.assertEqual((added.position, added.type, added.target_reps_min), (3, SetType.WORKING, None))
        empty = add_session_exercise(self.session, make_exercise("Curl"))
        empty.sets.all().delete()
        self.assertEqual((add_set(empty).position, add_set(empty).type), (1, SetType.WORKING))

    def test_only_an_undone_added_set_can_be_removed_and_places_close_up(self) -> None:
        first, second = add_set(self.bench_copy), add_set(self.bench_copy)
        log_set(second, 5, Decimal("60"))

        with self.assertRaisesMessage(TrainingError, "planned set stays"):
            remove_set(self.first_set(self.bench_copy))
        with self.assertRaisesMessage(TrainingError, "Undo the set first"):
            remove_set(second)
        remove_set(first)

        self.assertEqual(list(self.bench_copy.sets.values_list("position", "reps")), [(1, None), (2, None), (3, 5)])

    def test_skipping_is_refused_once_sets_are_done_and_logging_unskips(self) -> None:
        set_skipped(self.row_copy, True)
        log_set(self.first_set(self.row_copy), 8, Decimal("60"))
        self.row_copy.refresh_from_db()
        self.assertFalse(self.row_copy.skipped)

        with self.assertRaisesMessage(TrainingError, "undo them to skip"):
            set_skipped(self.row_copy, True)

    def test_swapping_keeps_the_sets_and_the_plan_link(self) -> None:
        dumbbell = make_exercise("Dumbbell press")

        swap_exercise(self.bench_copy, dumbbell)

        self.bench_copy.refresh_from_db()
        self.assertEqual(self.bench_copy.exercise, dumbbell)
        self.assertEqual(self.bench_copy.planned, PlannedExercise.objects.get(exercise=self.bench))
        self.assertEqual(self.bench_copy.sets.count(), 2)
        self.assertEqual(plan_of(self.workout), self.plan)

    def test_an_added_exercise_goes_last_with_one_working_set(self) -> None:
        added = add_session_exercise(self.session, make_exercise("Face pull"))

        self.assertEqual((added.position, added.planned), (3, None))
        self.assertEqual(
            list(added.sets.values_list("position", "type", "target_reps_min")), [(1, SetType.WORKING, None)]
        )

    def test_a_finished_session_can_be_corrected(self) -> None:
        finish_session(self.session, now=day(0) + timedelta(hours=1))

        log_set(self.first_set(self.bench_copy), 10, Decimal("40"))
        add_session_exercise(self.session, make_exercise("Curl"))

        self.assertEqual(SessionSet.objects.filter(done_at__isnull=False).count(), 1)
        self.assertEqual(self.session.exercises.count(), 3)

    def test_deleting_a_session_takes_its_log_and_leaves_the_plan(self) -> None:
        log_set(self.first_set(self.bench_copy), 10, Decimal("40"))
        delete_session(self.session)  # an open one
        finished = start_session(lifter(), self.workout, now=day(1))
        log_set(self.first_set(finished.exercises.get(position=1)), 10, Decimal("40"))
        finish_session(finished, now=day(1) + timedelta(hours=1))
        delete_session(finished)

        self.assertFalse(WorkoutSession.objects.exists())
        self.assertFalse(SessionExercise.objects.exists())
        self.assertFalse(SessionSet.objects.exists())
        self.assertEqual(plan_of(self.workout), self.plan)

    def test_the_summary_counts_against_the_plan(self) -> None:
        swap_exercise(self.bench_copy, make_exercise("Dumbbell press"))
        log_set(self.first_set(self.bench_copy), 10, Decimal("40"))
        set_skipped(self.row_copy, True)
        add_session_exercise(self.session, make_exercise("Face pull"))
        finish_session(self.session, now=day(0) + timedelta(minutes=75))

        result = summary(self.session)

        self.assertEqual((result.done, result.sets), (1, 3))  # the skipped row is out
        self.assertEqual(result.skipped, ["Barbell row"])
        self.assertEqual(result.added, ["Face pull"])
        self.assertEqual(result.swapped, [("Bench press", "Dumbbell press")])
        self.assertEqual(result.duration, timedelta(minutes=75))

    def test_a_free_session_has_nothing_added_and_an_open_one_no_duration(self) -> None:
        delete_session(self.session)
        free = start_session(lifter(), None, now=day(1))
        add_session_exercise(free, self.bench)

        result = summary(free)

        self.assertEqual((result.added, result.duration, result.sets), ([], None, 1))
