from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from training.models import PlannedSet, Program, SessionSet, SetType, WorkoutSession
from training.services.sessions import start_session

from .factories import WORK_6_8, day, lifter, make_exercise, make_program, make_workout


class ConstraintTests(TestCase):
    def setUp(self) -> None:
        self.squat = make_exercise("Back squat")
        self.program = make_program()
        self.workout = make_workout(self.program, "Lower A", [(self.squat, [WORK_6_8])])

    def test_only_one_program_is_active(self) -> None:
        make_program("Old", active=False)
        make_program("Older", active=False)

        with self.assertRaises(IntegrityError), transaction.atomic():
            Program.objects.create(user=lifter(), name="New", active=True)

    def test_planned_reps_are_a_range_from_one(self) -> None:
        planned = self.workout.exercises.get()
        for reps_min, reps_max in [(0, 5), (8, 6)]:
            with (
                self.subTest(reps_min=reps_min, reps_max=reps_max),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                PlannedSet.objects.create(
                    planned_exercise=planned, position=9, type=SetType.WORKING, reps_min=reps_min, reps_max=reps_max
                )

    def test_a_done_set_has_reps_and_no_negative_weight(self) -> None:
        session_set = SessionSet.objects.get(
            session_exercise__session=start_session(lifter(), self.workout, now=day(0))
        )

        with self.assertRaises(IntegrityError), transaction.atomic():
            SessionSet.objects.filter(pk=session_set.pk).update(done_at=day(0))
        with self.assertRaises(IntegrityError), transaction.atomic():
            SessionSet.objects.filter(pk=session_set.pk).update(reps=5, weight=-1, done_at=day(0))
        with self.assertRaises(IntegrityError), transaction.atomic():
            SessionSet.objects.filter(pk=session_set.pk).update(target_reps_min=8, target_reps_max=None)

    def test_a_session_finishes_after_it_starts(self) -> None:
        session = start_session(lifter(), None, now=day(0))

        with self.assertRaises(IntegrityError), transaction.atomic():
            WorkoutSession.objects.filter(pk=session.pk).update(finished_at=day(0) - timedelta(minutes=1))

    def test_an_exercise_in_use_cannot_be_deleted(self) -> None:
        with self.assertRaises(ProtectedError):
            self.squat.delete()

        self.workout.delete()
        start_session(lifter(), None, now=day(0)).exercises.create(position=1, exercise=self.squat)
        with self.assertRaises(ProtectedError):
            self.squat.delete()

    def test_names_read_as_themselves(self) -> None:
        self.assertEqual(
            [str(self.squat), str(self.program), str(self.workout)], ["Back squat", "Upper/Lower", "Lower A"]
        )
