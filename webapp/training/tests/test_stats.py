"""The stats page: what the log, the diary and the check-ins add up to."""

from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from training.models import CheckIn, CheckInMeasure, CheckInPhoto, Exercise, Meal, SetType
from training.services import stats as service

from .factories import WARMUP_10, WORK_6_8, day, lifter, make_exercise, make_program, make_workout, train

NOW = day(9)  # Wednesday 23 December 2026, 18:00 UTC


class StatsTests(TestCase):
    def setUp(self) -> None:
        self.me = lifter()
        self.client.force_login(self.me)
        self.squat = make_exercise("Back squat")
        self.dip = make_exercise("Dip", Exercise.Kind.BODYWEIGHT)

    def stats(self, weeks: int = 13) -> service.Stats:
        return service.stats(self.me, weeks, NOW)

    def eat(self, when: datetime, kcal: int | None, protein: int | None = 0, **more: Any) -> None:
        Meal.objects.create(user=self.me, event=uuid4(), eaten=when, kcal=kcal, protein=protein, **more)

    def tile(self, label: str) -> service.Tile:
        return next(tile for tile in self.stats().tiles if tile.label == label)

    def test_nothing_logged(self) -> None:
        self.assertEqual(
            self.stats(), service.Stats([], [], [], [], [], [], [], [], [], ["Calories a day", "Protein a day, g"])
        )
        page = self.client.get(reverse("training:stats"))
        self.assertContains(page, "Nothing to add up yet")

    def test_visits_sets_and_kilos_by_week(self) -> None:
        workout = make_workout(make_program(), "A", [(self.squat, [WARMUP_10, WORK_6_8, WORK_6_8])])
        train(workout, day(0), {self.squat: [(10, "40"), (8, "80"), (6, "80")]})
        train(workout, day(2), {self.squat: [(10, "40"), (8, "80")]})
        train(workout, day(8), {self.squat: [(10, "40"), (8, "82.5")]})
        train(workout, day(9) - timedelta(hours=3), {})  # opened, nothing done: no visit
        train(None, day(7), {self.squat: [(5, "200")]}, user=lifter("her"))
        found = self.stats()
        latest = [chart.latest for chart in found.training]
        self.assertEqual(latest, [f"week so far, 21–23 Dec: {said}" for said in ("1 visit", "1 set", "660 kg")])
        self.assertEqual(found.weeks_table[1]["visits"], 2)
        self.assertEqual(found.weeks_table[1]["sets"], 3)  # a warm-up is no working set
        self.assertEqual(found.weeks_table[1]["lifted"], f"{8 * 80 + 6 * 80 + 8 * 80:,}")
        self.assertEqual(self.tile("gym visits"), service.Tile("gym visits", "3", "2.1 a week, 60 min each"))

    def test_an_exercise_goes_by_the_heaviest_set_of_each_visit(self) -> None:
        Done = dict[Exercise, list[tuple[int, str | None]]]
        first: Done = {self.squat: [(8, "80"), (5, "90")], self.dip: [(8, None)]}
        second: Done = {self.squat: [(8, "95")], self.dip: [(11, None), (9, None)]}
        train(None, day(0), first, user=self.me)
        train(None, day(7), second, user=self.me)
        rows = {row.name: (row.now, row.change) for row in self.stats().exercises}
        self.assertEqual(rows, {"Back squat": ("95 kg × 8", "+5 kg"), "Dip": ("11 reps", "+3 reps")})

    def test_a_warm_up_is_no_progress(self) -> None:
        session = train(None, day(0), {self.squat: [(8, "80")]}, user=self.me)
        session.exercises.get().sets.update(type=SetType.WARMUP)
        self.assertEqual(self.stats().exercises, [])

    def test_a_day_of_food_counts_when_it_is_over_and_complete(self) -> None:
        self.eat(day(7), 1000, 50)
        self.eat(day(7) + timedelta(hours=1), 1000, 70)
        self.eat(day(8), 3000, 100)
        self.eat(day(9) - timedelta(hours=8), 400)  # today
        self.eat(day(1), 500)
        self.eat(day(1), None, None)  # no numbers yet
        found = self.stats()
        self.assertEqual(self.tile("calories"), service.Tile("calories", "2,500 kcal", "a day, over 2 days"))
        self.assertEqual(self.tile("protein").value, "110 g")
        self.assertEqual(found.food[0].latest, "week so far, 21–22 Dec: 2,500 kcal a day")
        self.assertEqual(found.food[0].marks[-2].text, "week of 14 Dec: no complete day")
        self.assertEqual(len(found.food_left_out), 1)

    def test_carbs_and_fat_count_the_days_that_have_them_and_leave_the_calories_alone(self) -> None:
        self.eat(day(7), 1000, 50, carbs=100, fat=0)
        self.eat(day(7) + timedelta(hours=1), 1000, 70, carbs=50, fat=0)
        self.eat(day(8), 3000, 100, carbs=300)
        self.eat(day(8) + timedelta(hours=1), 0, 0)  # neither is known
        found = self.stats()
        self.assertEqual(
            [chart.latest for chart in found.food],
            [
                "week so far, 21–22 Dec: 2,500 kcal a day",
                "week so far, 21–22 Dec: 110 g a day",
                "week so far, 21–22 Dec: 150 g a day",
                "week so far, 21–22 Dec: 0 g a day",
            ],
        )
        self.assertEqual(found.food_left_out, [])
        self.assertEqual(found.weeks_table[0]["food"], ["2,500", "110", "150", "0"])
        self.eat(day(7), 0, 0, carbs=5, carbs_source=Meal.Source.STALE, fat=5)
        self.assertEqual(self.stats().food_columns, ["Calories a day", "Protein a day, g", "Fat a day, g"])

    def test_the_body_over_time(self) -> None:
        today = timezone.localtime(NOW).date()
        for ago, weight, waist in ((400, 95, 99), (30, 82, 86), (2, "80.5", "84.5")):
            entry = CheckIn.objects.create(user=self.me, day=today - timedelta(days=ago), weight=weight)
            CheckInMeasure.objects.create(check_in=entry, part="waist", cm=waist)
            CheckInPhoto.objects.create(check_in=entry, view="front", jpeg=b"x")
        found = self.stats()
        self.assertEqual(self.tile("weight"), service.Tile("weight", "80.5 kg", "−1.5 kg since 23 Nov"))
        self.assertEqual([(row.now, row.change) for row in found.measures], [("84.5 cm", "−1.5 cm")])
        pair = found.photos[0]
        self.assertEqual(
            (pair.first.check_in.day, pair.last.check_in.day), (today - timedelta(30), today - timedelta(2))
        )

    def test_new_data_does_not_leave_empty_months(self) -> None:
        self.eat(day(8), 2000)
        self.assertEqual(len(self.stats(52).food[0].marks), service.SHORTEST)
        self.eat(day(9) - timedelta(weeks=20), 2000)
        self.assertEqual(len(self.stats(52).food[0].marks), 21)
        self.assertEqual(len(self.stats(13).food[0].marks), service.SHORTEST)

    def test_the_page_and_its_periods(self) -> None:
        now = timezone.now()
        for days in (1, 40):
            train(None, now - timedelta(days=days), {self.squat: [(8, "80")]}, user=self.me)
            entry = CheckIn.objects.create(user=self.me, day=(now - timedelta(days=days)).date(), weight=80)
            CheckInPhoto.objects.create(check_in=entry, view="side", jpeg=b"x")
        for asked, length in (("", 13), ("?weeks=52", 52), ("?weeks=9999", 13), ("?weeks=x", 13)):
            with self.subTest(asked=asked):
                page = self.client.get(reverse("training:stats") + asked)
                self.assertEqual(page.context["length"], length)
                self.assertContains(page, "Back squat")
                self.assertContains(page, "Lifted, kg")
                self.assertContains(page, "/training/body-photos/", count=4)
