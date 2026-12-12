from typing import Any

from django.test import TestCase

from training.models import PlannedExercise, PlannedSet, SessionExercise, SessionSet, SetType, Workout
from training.services.sessions import TrainingError, finish_session, open_session, start_session

from .factories import WARMUP_10, WORK_6_8, add_exercise, day, do, make_exercise, make_program, make_workout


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
        PlannedExercise.objects.filter(exercise=self.bench).update(note="Pause on the chest")

    def test_starting_from_a_workout_copies_its_exercises_and_sets(self) -> None:
        session = start_session(self.workout, now=day(0))

        self.assertEqual(session.title, "Upper A")
        self.assertEqual(session.workout, self.workout)
        self.assertIsNone(session.finished_at)
        exercises = list(session.exercises.all())
        self.assertEqual(
            [(e.position, e.exercise, e.note) for e in exercises],
            [
                (1, self.bench, "Pause on the chest"),
                (2, self.row, ""),
            ],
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
        session = start_session(None, now=day(0))

        self.assertEqual(session.title, "")
        self.assertIsNone(session.workout)
        self.assertFalse(session.exercises.exists())

    def test_only_one_session_is_open_at_a_time(self) -> None:
        session = start_session(self.workout, now=day(0))

        with self.assertRaisesMessage(TrainingError, "already open"):
            start_session(None, now=day(0))
        self.assertEqual(open_session(), session)

        finish_session(session, now=day(0))
        self.assertIsNone(open_session())
        start_session(None, now=day(1))

    def test_finishing_keeps_undone_sets_and_refuses_twice(self) -> None:
        session = start_session(self.workout, now=day(0))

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
        self.session = start_session(self.workout, now=day(0))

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
