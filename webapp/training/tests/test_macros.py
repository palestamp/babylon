"""Carbs and fat of a meal: optional, each on its own, and unknown is not zero."""

from typing import Any
from unittest.mock import patch

from django.urls import reverse

from training.models import Meal
from training.services.meals import request_estimate
from training.tasks import Estimate, Portion, Spent
from webapp.harness import run_tasks

from .test_meal_logging import MealCase

HAND, ESTIMATE, STALE = Meal.Source.HAND, Meal.Source.ESTIMATE, Meal.Source.STALE


def bread(carbs: float | None = 50, fat: float | None = 4, **extra: Any) -> Estimate:
    """100 g of it, so that a value per 100 g is the meal's."""
    portion = Portion(
        name="Bread", grams=100, kcal_per_100g=250, protein_g_per_100g=9, carbs_g_per_100g=carbs, fat_g_per_100g=fat
    )
    return Estimate(portions=[portion], assumptions="", **extra)


class MacrosCase(MealCase):
    def ask(self, meal: Meal, answer: Estimate) -> None:
        request_estimate(meal)
        with patch("training.tasks.estimate", return_value=answer):
            run_tasks()

    def assert_macros(self, meal: Meal, carbs: tuple[int | None, str], fat: tuple[int | None, str]) -> None:
        meal.refresh_from_db()
        self.assertEqual(((meal.carbs, meal.carbs_source), (meal.fat, meal.fat_source)), (carbs, fat))


class TypedTests(MacrosCase):
    def test_a_meal_is_logged_with_one_of_them_and_a_zero_is_kept(self) -> None:
        self.client.post(self.page, {"action": "add", "note": "Tea", "kcal": "2", "protein": "0", "fat": "0"})

        self.assert_macros(Meal.objects.get(), (None, ""), (0, HAND))
        page = self.client.get(self.page)
        self.assertEqual(page.context["optional"], "0 g fat")
        self.assertNotContains(page, "g carbs")

    def test_an_old_page_or_client_without_the_fields_changes_neither(self) -> None:
        meal = self.meal(kcal=100, protein=5, source=HAND, carbs=20, carbs_source=HAND)

        self.client.post(reverse("training:meal_correct", args=[meal.event]), {"kcal": "120", "protein": "5"})

        self.assert_macros(meal, (20, HAND), (None, ""))
        self.assertEqual(meal.kcal, 120)

    def test_the_day_says_how_many_meals_a_total_covers(self) -> None:
        self.meal(kcal=100, protein=5, source=HAND, carbs=20, carbs_source=HAND, fat=1, fat_source=HAND)
        self.meal(kcal=100, protein=5, source=HAND, carbs=30, carbs_source=HAND)
        self.meal()

        page = self.client.get(self.page)

        self.assertEqual(page.context["optional"], "50 g carbs (2 of 3 meals) · 1 g fat (1 of 3 meals)")
        self.assertEqual((page.context["kcal"], page.context["missing"]), (200, 1))

    def test_out_of_range_is_refused(self) -> None:
        response = self.client.post(self.page, {"action": "add", "note": "Tea", "carbs": "1001"})

        self.assertContains(response, "less than or equal to 1000")
        self.assertFalse(Meal.objects.exists())


class EstimatedTests(MacrosCase):
    def test_an_estimate_fills_what_was_not_typed(self) -> None:
        meal = self.meal(carbs=70, carbs_source=HAND)

        self.ask(meal, bread())

        self.assert_macros(meal, (70, HAND), (4, ESTIMATE))
        self.assertEqual((meal.kcal, meal.status), (250, "estimated"))

    def test_typing_one_while_an_estimate_is_on_its_way(self) -> None:
        meal = self.meal()
        request_estimate(meal)

        def answer(asked: Meal, spent: Spent, **kwargs: Any) -> Estimate:
            self.edit(meal, carbs="0")
            return bread()

        with patch("training.tasks.estimate", side_effect=answer):
            run_tasks()

        self.assert_macros(meal, (0, HAND), (4, ESTIMATE))
        self.assertEqual(meal.kcal, 250)

    def test_a_missing_or_impossible_value_spoils_only_its_number(self) -> None:
        meal = self.meal()
        self.ask(meal, bread(carbs=None, fat=140))
        self.assert_macros(meal, (None, ""), (None, ""))
        self.assertEqual(meal.kcal, 250)

    def test_a_new_estimate_replaces_an_old_one_and_an_emptied_field(self) -> None:
        meal = self.meal(fat=9, fat_source=HAND)
        self.ask(meal, bread())
        self.edit(meal, fat="")
        self.assert_macros(meal, (50, ESTIMATE), (None, ""))

        self.ask(meal, bread(carbs=None, fat=6))

        self.assert_macros(meal, (None, ""), (6, ESTIMATE))

    def test_a_changed_note_puts_estimated_ones_out_of_date_and_keeps_typed_ones(self) -> None:
        meal = self.meal()
        self.ask(meal, bread())
        self.edit(meal, fat="5")
        self.edit(meal, note="Two slices")
        self.assert_macros(meal, (50, STALE), (5, HAND))
        page = self.client.get(self.page)
        self.assertEqual(page.context["optional"], "5 g fat")
        self.assertContains(page, "<s>250 kcal · 9 g protein · 50 g carbs</s>")

        self.edit(meal, kcal="500", protein="18")  # typing the calories doesn't bring the old carbs back
        self.assert_macros(meal, (50, STALE), (5, HAND))
        page = self.client.get(self.page)
        self.assertEqual((page.context["kcal"], page.context["optional"]), (500, "5 g fat"))

        self.client.post(reverse("training:meal_correct", args=[meal.event]), {"action": "keep"})
        self.assert_macros(meal, (50, HAND), (5, HAND))
        self.assertEqual(self.client.get(self.page).context["optional"], "50 g carbs · 5 g fat")
