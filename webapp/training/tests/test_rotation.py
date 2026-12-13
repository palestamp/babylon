from django.test import TestCase

from training.models import Workout
from training.services.rotation import next_workout
from training.services.sessions import start_session

from .factories import day, lifter, make_program, make_workout, train


class NextWorkoutTests(TestCase):
    def setUp(self) -> None:
        self.program = make_program()
        self.a, self.b, self.c = (make_workout(self.program, name) for name in "ABC")

    def test_a_program_without_sessions_starts_at_its_first_workout(self) -> None:
        self.assertEqual(next_workout(self.program), self.a)

    def test_a_program_without_workouts_has_no_next(self) -> None:
        self.assertIsNone(next_workout(make_program("Empty", active=False)))

    def test_follows_the_rotation_and_wraps(self) -> None:
        expected: list[Workout] = []
        for offset, workout in enumerate([self.a, self.b, self.c]):
            train(workout, day(offset), {})
            expected.append(next_workout(self.program) or self.a)

        self.assertEqual(expected, [self.b, self.c, self.a])

    def test_out_of_order_follows_what_you_did(self) -> None:
        train(self.a, day(0), {})
        train(self.c, day(2), {})  # B was suggested

        self.assertEqual(next_workout(self.program), self.a)

    def test_open_free_and_other_program_sessions_do_not_count(self) -> None:
        train(self.a, day(0), {})
        train(None, day(1), {})
        train(make_workout(make_program("Other", active=False), "X"), day(2), {})
        start_session(lifter(), self.c, now=day(3))  # still open

        self.assertEqual(next_workout(self.program), self.b)

    def test_a_deleted_workout_drops_out_and_the_one_before_it_counts(self) -> None:
        train(self.a, day(0), {})
        train(self.b, day(1), {})
        self.b.delete()

        self.assertEqual(next_workout(self.program), self.c)

    def test_the_latest_session_counts_not_the_latest_entered(self) -> None:
        train(self.b, day(5), {})
        train(self.a, day(1), {})  # logged afterwards, done earlier

        self.assertEqual(next_workout(self.program), self.c)
