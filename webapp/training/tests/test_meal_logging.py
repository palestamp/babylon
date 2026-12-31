from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from training.models import Meal, MealEstimate
from training.services.meals import request_estimate
from training.tasks import Estimate, Portion, Spent
from webapp.harness import run_tasks

from .factories import lifter

AMSTERDAM = ZoneInfo("Europe/Amsterdam")


def egg() -> Estimate:
    portion = Portion(name="Egg", grams=50, kcal_per_100g=150, protein_g_per_100g=12)
    return Estimate(portions=[portion], assumptions="One egg.")


@override_settings(OPENAI_API_KEY="test", TIME_ZONE="Europe/Amsterdam")
class MealCase(TestCase):
    def setUp(self) -> None:
        self.me = lifter()
        self.client.force_login(self.me)
        self.page = reverse("training:meals")

    def meal(self, **fields: Any) -> Meal:
        return Meal.objects.create(user=self.me, event=uuid4(), **{"note": "2 eggs", **fields})

    def edit(self, meal: Meal, **data: str) -> Any:
        """Post the edit form as the page would send it, with `data` typed over what it showed."""
        meal.refresh_from_db()
        eaten = timezone.localtime(meal.eaten).strftime("%Y-%m-%dT%H:%M")
        shown = {
            "note": meal.note,
            "eaten": eaten,
            "kcal": meal.kcal,
            "protein": meal.protein,
            "carbs": meal.carbs,
            "fat": meal.fat,
        }
        form = {name: "" if value is None else str(value) for name, value in shown.items()}
        hidden = {f"initial-{name}": value for name, value in form.items()}
        return self.client.post(reverse("training:meal_correct", args=[meal.event]), {**hidden, **form, **data})

    def estimated(self) -> Meal:
        meal = self.meal()
        request_estimate(meal)
        with patch("training.tasks.estimate", return_value=egg()):
            run_tasks()
        meal.refresh_from_db()
        return meal


class StaleEstimateTests(MealCase):
    """An estimate is of one note and photo."""

    def test_a_note_changed_before_pickup_sends_nothing(self) -> None:
        meal = self.meal()
        request_estimate(meal)
        self.edit(meal, note="6 eggs")

        with patch("training.tasks.estimate") as ask:
            run_tasks()

        ask.assert_not_called()
        meal.refresh_from_db()
        self.assertEqual((meal.kcal, meal.status, meal.assumptions), (None, "saved", ""))
        self.assertEqual(MealEstimate.objects.get().outcome, "skipped")

    def test_a_note_changed_while_the_ai_thinks_keeps_the_old_answer_out(self) -> None:
        meal = self.meal()
        request_estimate(meal)

        def answer(asked: Meal, spent: Spent, **kwargs: Any) -> Estimate:
            self.edit(meal, note="6 eggs")
            return egg()

        with patch("training.tasks.estimate", side_effect=answer):
            run_tasks()

        meal.refresh_from_db()
        self.assertEqual((meal.note, meal.kcal, meal.status), ("6 eggs", None, "saved"))
        self.assertEqual(MealEstimate.objects.get().outcome, "superseded")

    def test_old_numbers_stop_counting_until_kept(self) -> None:
        meal = self.estimated()
        self.edit(meal, note="6 eggs")

        meal.refresh_from_db()
        self.assertEqual((meal.kcal, meal.source, meal.assumptions), (75, Meal.Source.STALE, ""))
        page = self.client.get(self.page)
        self.assertEqual((page.context["kcal"], page.context["missing"]), (0, 1))
        self.assertContains(page, "keep these numbers")

        self.client.post(reverse("training:meal_correct", args=[meal.event]), {"action": "keep"})

        meal.refresh_from_db()
        self.assertEqual((meal.source, meal.status), (Meal.Source.HAND, "manual"))
        self.assertEqual(self.client.get(self.page).context["kcal"], 75)

    def test_typed_numbers_and_a_new_time_stay_good(self) -> None:
        meal = self.estimated()
        earlier = (timezone.localtime() - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M")
        self.edit(meal, eaten=earlier)
        meal.refresh_from_db()
        self.assertEqual(meal.source, Meal.Source.ESTIMATE)

        self.edit(meal, note="6 eggs", kcal="450", protein="36")
        self.edit(meal, note="6 boiled eggs")

        meal.refresh_from_db()
        self.assertEqual((meal.kcal, meal.source), (450, Meal.Source.HAND))


class AddingTests(MealCase):
    def add(self, day: date | None = None, **data: str) -> Any:
        url = self.page if day is None else f"{self.page}?day={day}"
        return self.client.post(url, {"action": "add", "event": str(uuid4()), "note": "Soup", **data})

    def test_an_earlier_day_with_numbers_in_one_go(self) -> None:
        day = timezone.localdate() - timedelta(days=3)

        response = self.add(day, eaten=f"{day}T12:30", kcal="300", protein="10", estimate="1")

        self.assertRedirects(response, f"{self.page}?day={day}")
        meal = Meal.objects.get()
        self.assertEqual((meal.kcal, meal.source, meal.eaten_by_hand), (300, Meal.Source.HAND, True))
        self.assertEqual(timezone.localtime(meal.eaten).strftime("%H:%M"), "12:30")
        self.assertFalse(MealEstimate.objects.exists())  # typed numbers are never sent

    def test_a_refused_meal_keeps_what_was_typed(self) -> None:
        yesterday = timezone.localdate() - timedelta(days=1)

        for day, data, why in (
            (None, {"kcal": "122"}, "Enter both kcal and protein"),
            (yesterday, {}, "an earlier day needs a time"),
        ):
            with self.subTest(why):
                response = self.add(day, **data)

                self.assertContains(response, why)
                self.assertContains(response, "Soup</textarea>")
        self.assertFalse(Meal.objects.exists())

    def test_a_refused_edit_shows_the_day_with_the_form_open(self) -> None:
        meal = self.meal()

        response = self.edit(meal, note="3 eggs", kcal="122")

        self.assertContains(response, "Enter both kcal and protein", status_code=400)
        self.assertContains(response, "3 eggs</textarea>", status_code=400)
        self.assertContains(response, 'name="initial-note" value="2 eggs"', status_code=400)

    def test_the_count_of_missing_meals_links_to_the_first(self) -> None:
        meal = self.meal()

        self.assertContains(self.client.get(self.page), f"&amp;edit={meal.pk}#meal-{meal.pk}")
        self.assertTrue(self.client.get(self.page, {"edit": meal.pk}).context["rows"][0].opened)


class DayBoundsTests(MealCase):
    def test_a_day_runs_from_local_midnight_to_the_next(self) -> None:
        for day in (date(2026, 3, 29), date(2026, 10, 25)):
            with self.subTest(day=day):
                Meal.objects.all().delete()
                start = datetime(day.year, day.month, day.day, tzinfo=AMSTERDAM)
                end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=AMSTERDAM)
                second = timedelta(seconds=1)
                for when in (start - second, start, end - second, end):
                    self.meal(eaten=when, note=f"{when:%d %H:%M:%S}")
                Meal.objects.update(logged=start)

                page = self.client.get(self.page, {"day": str(day)})

                self.assertEqual([row.meal.eaten for row in page.context["rows"]], [end - second, start])
                self.assertEqual(sorted(m.eaten for m in page.context["elsewhere"]), [start - second, end])

    def test_the_diary_reads_use_the_index_on_person_and_time(self) -> None:
        start = timezone.now()
        for column in ("eaten", "logged"):
            query = Meal.objects.of(self.me).filter(**{f"{column}__gte": start, f"{column}__lt": start})
            self.assertIn(f"user_id=? AND {column}>? AND {column}<?", query.explain())
