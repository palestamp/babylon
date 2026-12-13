from decimal import Decimal

from django.test import TestCase

from training.models import Exercise, SessionSet, SetType, WorkoutSession
from training.services.last_time import last_sets
from training.services.sessions import finish_session, start_session

from .factories import (
    WARMUP_10,
    WORK_6_8,
    add_exercise,
    day,
    do,
    lifter,
    make_exercise,
    make_program,
    make_workout,
    train,
)

Shown = tuple[int | None, Decimal | None] | None


def shown(session: WorkoutSession, exercise: Exercise) -> list[Shown]:
    """Last time's (reps, weight) next to each set of `exercise` in `session`, None where there is none."""
    found = last_sets(session)
    rows: list[Shown] = []
    for session_set in SessionSet.objects.filter(
        session_exercise__session=session, session_exercise__exercise=exercise
    ):
        previous = found.get(session_set.pk)
        rows.append((previous.reps, previous.weight) if previous else None)
    return rows


def kg(value: str) -> Decimal:
    return Decimal(value)


class LastSetsTests(TestCase):
    def setUp(self) -> None:
        self.squat = make_exercise("Back squat")
        program = make_program()
        self.heavy = make_workout(program, "Lower A", [(self.squat, [WARMUP_10, WORK_6_8, WORK_6_8])])
        self.light = make_workout(program, "Lower B", [(self.squat, [WORK_6_8])])

    def test_first_time_shows_nothing(self) -> None:
        session = start_session(lifter(), self.heavy, now=day(0))

        self.assertEqual(shown(session, self.squat), [None, None, None])

    def test_shows_the_latest_earlier_finished_session(self) -> None:
        train(self.heavy, day(0), {self.squat: [(10, "40"), (8, "80"), (7, "80")]})
        train(self.heavy, day(2), {self.squat: [(10, "40"), (8, "82.5"), (8, "82.5")]})
        train(self.heavy, day(9), {self.squat: [(10, "40"), (5, "100"), (5, "100")]})  # after the one we look at

        session = start_session(lifter(), self.heavy, now=day(4))

        self.assertEqual(shown(session, self.squat), [(10, kg("40")), (8, kg("82.5")), (8, kg("82.5"))])

    def test_the_same_planned_exercise_wins_over_the_same_exercise_elsewhere(self) -> None:
        train(self.heavy, day(0), {self.squat: [(10, "40"), (8, "80"), (8, "80")]})
        train(self.light, day(1), {self.squat: [(12, "60")]})

        heavy = start_session(lifter(), self.heavy, now=day(3))
        self.assertEqual(shown(heavy, self.squat), [(10, kg("40")), (8, kg("80")), (8, kg("80"))])
        finish_session(heavy, now=day(3))  # nothing done: it is not "last time" for anyone

        light = start_session(lifter(), self.light, now=day(4))
        self.assertEqual(shown(light, self.squat), [(12, kg("60"))])

    def test_without_a_planned_exercise_the_latest_time_anywhere_counts(self) -> None:
        train(self.heavy, day(0), {self.squat: [(10, "40"), (8, "80")]})
        train(self.light, day(1), {self.squat: [(12, "60")]})

        session = start_session(lifter(), None, now=day(3))
        add_exercise(session, self.squat, sets=2)

        self.assertEqual(shown(session, self.squat), [(12, kg("60")), None])

    def test_a_swapped_exercise_shows_its_own_history_not_the_slot_s(self) -> None:
        press = make_exercise("Leg press")
        train(self.heavy, day(0), {self.squat: [(10, "40"), (8, "80"), (8, "80")]})
        train(None, day(1), {press: [(10, "150")]})

        session = start_session(lifter(), self.heavy, now=day(3))
        session.exercises.update(exercise=press)  # the rack is taken

        self.assertEqual(shown(session, press), [None, (10, kg("150")), None])

    def test_sets_match_by_type_and_order_so_an_extra_warm_up_shifts_nothing(self) -> None:
        last = start_session(lifter(), self.heavy, now=day(0))
        squat = last.exercises.get()
        SessionSet.objects.filter(session_exercise=squat, position=2).update(type=SetType.WARMUP)  # a second warm-up
        SessionSet.objects.create(session_exercise=squat, position=4, type=SetType.WORKING)
        for session_set, (reps, weight) in zip(
            squat.sets.all(), [(10, "20"), (5, "60"), (8, "80"), (7, "80")], strict=True
        ):
            do(session_set, reps, weight)
        finish_session(last, now=day(0))

        session = start_session(lifter(), self.heavy, now=day(2))

        self.assertEqual(shown(session, self.squat), [(10, kg("20")), (8, kg("80")), (7, kg("80"))])

    def test_undone_sets_and_skipped_exercises_are_not_last_time(self) -> None:
        train(self.heavy, day(0), {self.squat: [(10, "40"), (8, "80")]})  # the third set was missed
        skipped = start_session(lifter(), self.heavy, now=day(2))
        skipped.exercises.update(skipped=True)
        finish_session(skipped, now=day(2))

        session = start_session(lifter(), self.heavy, now=day(4))

        self.assertEqual(shown(session, self.squat), [(10, kg("40")), (8, kg("80")), None])

    def test_bodyweight_shows_the_added_load_or_none(self) -> None:
        pull_up = make_exercise("Pull-up", Exercise.Kind.BODYWEIGHT)
        train(None, day(0), {pull_up: [(8, None), (5, "10")]})

        session = start_session(lifter(), None, now=day(2))
        add_exercise(session, pull_up, sets=2)

        self.assertEqual(shown(session, pull_up), [(8, None), (5, kg("10"))])
