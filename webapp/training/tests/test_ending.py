"""Ending a session (nothing done, left open) and correcting it afterwards."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from training.models import WorkoutSession
from training.services.muscle_load import overview
from training.services.rotation import next_workout
from training.services.sessions import finish_session, log_set, start_session, unlog_set
from training.services.stats import stats

from .factories import WORK_6_8, day, lifter, make_exercise, make_program, make_workout


class Visits(TestCase):
    def setUp(self) -> None:
        self.client.force_login(lifter())
        self.bench = make_exercise("Bench press")
        self.bench.muscles.create(muscle="chest", role="primary")
        program = make_program()
        self.first = make_workout(program, "Upper A", [(self.bench, [WORK_6_8, WORK_6_8])])
        self.second = make_workout(program, "Lower A", [(make_exercise("Squat"), [WORK_6_8])])
        self.program = program

    def start(self, ago: timedelta = timedelta(hours=1)) -> WorkoutSession:
        return start_session(lifter(), self.first, now=timezone.now() - ago)

    def post(self, route: str, pk: int, **data: Any) -> Any:
        return self.client.post(reverse(f"training:{route}", args=[pk]), data)


class LateCorrectionTests(Visits):
    def test_a_set_filled_in_after_the_visit_was_lifted_at_its_end(self) -> None:
        session = start_session(lifter(), self.first, now=day(0))
        finish_session(session, now=day(0) + timedelta(hours=1))
        session_set = session.exercises.get().sets.get(position=1)

        log_set(session_set, 7, Decimal("72.5"), now=day(14))

        session_set.refresh_from_db()
        self.assertEqual(session_set.done_at, session.finished_at)

    def test_an_old_late_stamp_is_read_as_the_end_of_the_visit(self) -> None:
        session = start_session(lifter(), self.first, now=day(0))
        finish_session(session, now=day(0) + timedelta(hours=1))
        session.exercises.get().sets.update(done_at=day(14), reps=7, weight=Decimal("72.25"))

        chest = next(row for row in overview(lifter(), now=day(14)).rows if row.muscle == "chest")
        lifted = stats(lifter(), 13, now=day(14))

        self.assertEqual((chest.this_week, chest.history[-3]), (0, 2))
        self.assertEqual(chest.state.last_trained, day(0) + timedelta(hours=1))
        # 2 x 7 x 72.25 is 1011.5: added whole, then rounded half up
        self.assertIn("1,012", str(lifted))

    def test_a_visit_past_sunday_midnight_counts_in_the_week_it_started(self) -> None:
        sunday = day(6) + timedelta(hours=4, minutes=30)  # 23:30 in Amsterdam
        session = start_session(lifter(), self.first, now=sunday)
        log_set(session.exercises.get().sets.get(position=1), 8, None, now=sunday + timedelta(hours=1))

        chest = next(row for row in overview(lifter(), now=day(7)).rows if row.muscle == "chest")

        self.assertEqual((chest.this_week, chest.last_week), (0, 1))


class EmptyFinishTests(Visits):
    def test_finishing_with_nothing_done_asks_first(self) -> None:
        session = self.start()

        response = self.post("session_finish", session.pk)

        self.assertContains(response, "skip Upper A, next is Lower A")
        session.refresh_from_db()
        self.assertIsNone(session.finished_at)
        self.post("session_finish", session.pk, empty="keep")
        self.assertEqual(next_workout(self.program), self.second)

    def test_discarding_keeps_a_session_that_has_a_set_by_now(self) -> None:
        session = self.start()
        log_set(session.exercises.get().sets.get(position=1), 8, Decimal("60"))

        self.post("session_delete", session.pk, empty_only="1")
        self.assertTrue(WorkoutSession.objects.filter(pk=session.pk).exists())
        unlog_set(session.exercises.get().sets.get(position=1))
        self.post("session_delete", session.pk, empty_only="1")
        self.assertFalse(WorkoutSession.objects.exists())

    def test_undoing_the_last_set_says_what_the_session_still_counts_as(self) -> None:
        session = self.start()
        session_set = session.exercises.get().sets.get(position=1)
        log_set(session_set, 8, Decimal("60"))
        finish_session(session)

        response = self.post("set_unlog", session_set.pk)

        self.assertContains(response, 'hx-swap-oob="true"')
        self.assertContains(response, "still counts as Upper A, so Lower A is next")


class LeftOpenTests(Visits):
    def test_it_can_end_at_the_last_set(self) -> None:
        session = self.start(timedelta(days=2))
        last = timezone.now() - timedelta(days=2) + timedelta(minutes=40)
        log_set(session.exercises.get().sets.get(position=1), 8, Decimal("60"), now=last)

        page = self.client.get(reverse("training:session", args=[session.pk]))
        self.assertContains(page, "at your last set")
        self.post("session_finish", session.pk, end="last")

        session.refresh_from_db()
        self.assertEqual(session.finished_at, last)

    def test_a_chosen_end_stays_between_start_and_now_and_can_be_corrected(self) -> None:
        session = self.start(timedelta(days=2))
        log_set(session.exercises.get().sets.get(position=1), 8, Decimal("60"))

        def written(ago: timedelta) -> str:
            return f"{timezone.localtime(timezone.now() - ago):%Y-%m-%dT%H:%M}"

        for wrong in (written(timedelta(days=3)), written(timedelta(days=-1)), "", "nonsense"):
            self.post("session_finish", session.pk, end="chosen", ended=wrong)
            session.refresh_from_db()
            self.assertIsNone(session.finished_at, wrong)
        self.post("session_finish", session.pk, end="chosen", ended=written(timedelta(days=1)))
        self.post("session_end", session.pk, ended=written(timedelta(hours=47)))

        session.refresh_from_db()
        assert session.finished_at is not None
        self.assertAlmostEqual((session.finished_at - session.started_at).total_seconds(), 3600, delta=90)
