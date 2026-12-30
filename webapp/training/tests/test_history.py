from datetime import timedelta

from django.test import TestCase
from django.urls import reverse

from training.models import SetType, WorkoutSession
from training.services import history

from .factories import WARMUP_10, WORK_6_8, day, lifter, make_exercise, make_program, make_workout, train


class HistoryTests(TestCase):
    def setUp(self) -> None:
        self.me = lifter()
        self.her = lifter("her")
        self.bench = make_exercise("Bench press")
        self.workout = make_workout(make_program(), "A", [(self.bench, [WARMUP_10, WORK_6_8, WORK_6_8])])
        self.client.force_login(self.me)
        self.page = reverse("training:exercise_history", args=[self.bench.pk])

    def test_a_visit_shows_every_set(self) -> None:
        train(self.workout, day(0), {self.bench: [(10, "40"), (8, "72.5")]})

        response = self.client.get(self.page)

        for said in ("40 kg × 10", "warm-up", "72.5 kg × 8", "planned 6–8", "not done"):
            self.assertContains(response, said)

    def test_only_my_visits_and_sessions(self) -> None:
        train(None, day(0), {self.bench: [(5, "111")]}, user=self.her)
        mine = train(None, day(1), {self.bench: [(5, "60")]}, user=self.me)

        visits = self.client.get(self.page)
        listed = self.client.get(reverse("training:sessions"), {"exercise": self.bench.pk})

        self.assertNotContains(visits, "111 kg")
        self.assertEqual([item.session_id for item in visits.context["visits"]], [mine.pk])
        self.assertEqual([row.pk for row in listed.context["rows"]], [mine.pk])

    def test_earlier_pages_go_on_where_the_last_stopped_also_with_equal_times(self) -> None:
        made = [train(None, day(n // 2), {self.bench: [(5, "60")]}, user=self.me).pk for n in range(8)]

        first, older = history.visits(self.me, self.bench.pk)
        rest, end = history.visits(self.me, self.bench.pk, history.Cursor.read(str(older)))

        self.assertEqual([item.session_id for item in [*first, *rest]], made[::-1])
        self.assertIsNone(end)
        self.assertContains(self.client.get(self.page), "earlier")

    def test_all_sessions_reach_past_the_recent_ones(self) -> None:
        for n in range(history.SESSIONS + 2):
            train(None, day(0) + timedelta(hours=n), {self.bench: [(5, "60")]}, user=self.me)
        url = reverse("training:sessions")

        first = self.client.get(url)
        older = self.client.get(url, {"before": str(first.context["older"])})

        self.assertEqual(len(first.context["rows"]), history.SESSIONS)
        self.assertEqual(len(older.context["rows"]), 2)
        self.assertEqual(self.client.get(url, {"before": "nonsense_x"}).status_code, 200)
        self.assertEqual(WorkoutSession.objects.count(), history.SESSIONS + 2)

    def test_inside_a_session_the_same_slot_is_marked_and_a_swap_is_said(self) -> None:
        train(self.workout, day(0), {self.bench: [(10, "40")]})
        train(None, day(1), {self.bench: [(5, "60")]}, user=self.me)
        now = train(self.workout, day(2), {self.bench: [(10, "40")]})
        item = now.exercises.get()

        response = self.client.get(self.page, {"slot": item.pk}, headers={"HX-Request": "true"})

        self.assertTemplateNotUsed(response, "training/base.html")
        self.assertContains(response, "same plan slot", count=2)  # not the free session
        self.assertEqual(item.sets.filter(type=SetType.WARMUP).count(), 1)
