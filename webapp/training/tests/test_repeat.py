"""Repeating a recent meal: a draft of it to change and save as a meal of its own."""

from datetime import datetime, time, timedelta
from typing import Any
from uuid import uuid4

from django.utils import timezone

from training.models import Meal, MealEstimate

from .factories import lifter
from .test_meal_logging import MealCase

HAND, ESTIMATE, STALE = Meal.Source.HAND, Meal.Source.ESTIMATE, Meal.Source.STALE


class RepeatCase(MealCase):
    def setUp(self) -> None:
        super().setUp()
        self.source = self.meal(
            note="Porridge",
            eaten=timezone.now() - timedelta(days=3),
            jpeg=b"photo",
            kcal=300,
            protein=12,
            source=ESTIMATE,
            status="estimated",
            assumptions="Oats ≈ 60 g. With milk",
            carbs=50,
            carbs_source=ESTIMATE,
            fat=6,
            fat_source=HAND,
        )

    def draft(self, day: str = "", source: Meal | None = None) -> Any:
        return self.client.get(self.page, {"day": day, "repeat": str((source or self.source).event)})

    def repeat(self, day: str = "", **changes: Any) -> Any:
        """Send the draft as the page shows it, with `changes` typed over it."""
        page = self.draft(day)
        shown = {
            name: page.context["add"][name].value() for name in ("note", "eaten", "kcal", "protein", "carbs", "fat")
        }
        shown["eaten"] = shown["eaten"].strftime("%Y-%m-%dT%H:%M")
        data = {name: "" if value is None else value for name, value in shown.items()}
        data |= {"action": "add", "event": page.context["event"], "repeat": page.context["repeat"], "estimate": "1"}
        return self.client.post(f"{self.page}?day={day}", {**data, **changes})

    def saved(self) -> Meal:
        return Meal.objects.of(self.me).exclude(pk=self.source.pk).get()

    def sources(self) -> tuple[str, str, str]:
        meal = self.saved()
        return meal.source, meal.carbs_source, meal.fat_source


class DraftTests(RepeatCase):
    def test_the_draft_is_filled_in_and_saves_nothing(self) -> None:
        page = self.draft()

        initial = page.context["add"].initial
        self.assertEqual(
            [initial[name] for name in ("note", "kcal", "protein", "carbs", "fat")], ["Porridge", 300, 12, 50, 6]
        )
        self.assertLess(timezone.localtime() - initial["eaten"], timedelta(minutes=2))
        self.assertContains(page, "Porridge</textarea>")
        self.assertNotContains(page, "add-estimate")
        self.assertContains(self.client.get(self.page), "add-estimate")
        self.assertEqual(Meal.objects.count(), 1)

    def test_an_earlier_day_gets_the_time_the_meal_had(self) -> None:
        day = timezone.localdate() - timedelta(days=1)

        eaten = self.draft(day.isoformat()).context["add"].initial["eaten"]

        had = timezone.localtime(self.source.eaten)
        self.assertEqual(eaten, datetime(day.year, day.month, day.day, had.hour, had.minute))

    def test_unknown_and_out_of_date_numbers_are_left_blank(self) -> None:
        Meal.objects.update(source=STALE, status="saved", carbs=None, carbs_source="")

        initial = self.draft().context["add"].initial

        self.assertEqual([initial[name] for name in ("kcal", "protein", "carbs", "fat")], [None, None, None, 6])

    def test_a_photo_without_a_word_is_called_what_the_ai_saw(self) -> None:
        Meal.objects.update(note="")

        self.assertEqual(self.draft().context["add"].initial["note"], "Oats ≈ 60 g")

    def test_the_list_has_each_of_my_meals_once_newest_first(self) -> None:
        now = timezone.now()
        self.meal(note="porridge ", eaten=now - timedelta(hours=20))
        self.meal(note="", jpeg=b"photo")  # nobody said what it was
        Meal.objects.create(user=lifter("her"), event=uuid4(), note="Her soup")
        for n in range(12):
            self.meal(note=f"Snack {n}", eaten=now - timedelta(days=1, hours=n))

        empty = (timezone.localdate() - timedelta(days=30)).isoformat()  # a day without meals: all are "recent"
        names = [name for _, name in self.client.get(self.page, {"day": empty}).context["repeatable"]]

        self.assertEqual(names, ["porridge ", *(f"Snack {n}" for n in range(9))])

    def test_the_picker_has_the_days_own_meals_however_old_and_not_twice(self) -> None:
        noon = timezone.make_aware(datetime.combine(timezone.localdate() - timedelta(days=200), time(12)))
        old = [self.meal(note="Old stew", eaten=noon), self.meal(note="Old stew", eaten=noon + timedelta(hours=1))]
        photo = self.meal(note="", jpeg=b"photo", eaten=noon + timedelta(hours=2))
        self.meal(note="old  STEW", eaten=noon + timedelta(days=100))  # the same by name, on another day
        day = noon.date().isoformat()

        page = self.client.get(self.page, {"day": day})

        for meal in (*old, photo):
            self.assertContains(page, f"?day={day}&amp;repeat={meal.event}", count=1)
        self.assertEqual([name for _, name in page.context["repeatable"]], ["Porridge"])
        self.assertNotContains(page, "repeat today")
        self.assertContains(self.draft(day, photo), "eaten today, now")
        self.assertNotContains(self.draft(), "eaten today, now")

    def test_someone_elses_meal_is_not_found(self) -> None:
        hers = Meal.objects.create(user=lifter("her"), event=uuid4(), note="Her soup")

        self.assertEqual(self.draft(source=hers).status_code, 404)
        self.assertEqual(self.client.get(self.page, {"repeat": "x"}).status_code, 404)


class SavingTests(RepeatCase):
    def test_a_repeat_is_a_meal_of_its_own(self) -> None:
        before = Meal.objects.values().get()

        self.assertRedirects(self.repeat(), self.page)

        meal = self.saved()
        self.assertNotEqual(meal.event, self.source.event)
        self.assertEqual((meal.note, meal.counted, bytes(meal.jpeg)), ("Porridge", (300, 12, 50, 6), b""))
        self.assertEqual((meal.status, meal.assumptions), ("estimated", "Oats ≈ 60 g. With milk"))
        self.assertEqual(self.sources(), (ESTIMATE, ESTIMATE, HAND))
        self.assertEqual(Meal.objects.values().get(pk=self.source.pk), before)
        self.assertFalse(MealEstimate.objects.exists())

    def test_the_title_comes_along_while_it_is_the_same_meal(self) -> None:
        Meal.objects.update(title="Oat porridge")
        self.assertEqual(self.client.get(self.page).context["repeatable"], [(self.source, "Oat porridge")])
        for note, title in (("Porridge", "Oat porridge"), ("Soup", "")):
            with self.subTest(note=note):
                self.repeat(note=note)
                self.assertEqual(self.saved().title, title)
                self.saved().delete()

    def test_changed_numbers_are_the_persons_own(self) -> None:
        self.repeat(kcal="350", fat="")

        self.assertEqual(self.sources(), (HAND, ESTIMATE, ""))
        self.assertEqual((self.saved().status, self.saved().counted), ("manual", (350, 12, 50, None)))

    def test_estimated_numbers_of_another_description_wait_to_be_kept(self) -> None:
        self.repeat(note="Porridge with a banana")

        self.assertEqual(self.sources(), (STALE, STALE, HAND))
        self.assertContains(self.client.get(self.page), "keep these numbers")

    def test_a_repeat_without_numbers_asks_for_no_estimate(self) -> None:
        self.repeat(kcal="", protein="")

        self.assertEqual((self.saved().status, self.saved().source), ("saved", ""))
        self.assertFalse(MealEstimate.objects.exists())

    def test_the_same_draft_sent_twice_is_one_meal(self) -> None:
        event = str(uuid4())
        self.repeat(event=event)
        self.repeat(event=event, note="Again")

        self.assertEqual(self.saved().note, "Porridge")

    def test_an_earlier_day_is_kept_and_a_refused_draft_stays_one(self) -> None:
        day = (timezone.localdate() - timedelta(days=1)).isoformat()

        refused = self.repeat(day, protein="")
        self.assertContains(refused, "Enter both kcal and protein")
        self.assertTrue(refused.context["repeating"])
        self.assertContains(refused, f'name="repeat" value="{self.source.event}"')

        self.assertRedirects(self.repeat(day), f"{self.page}?day={day}")
        self.assertEqual(timezone.localdate(self.saved().eaten).isoformat(), day)

    def test_a_source_deleted_meanwhile_or_not_mine_says_nothing_of_the_numbers(self) -> None:
        hers = Meal.objects.create(
            user=lifter("her"),
            event=uuid4(),
            note="Porridge",
            kcal=300,
            protein=12,
            source=ESTIMATE,
            assumptions="Hers",
        )
        self.repeat(repeat=str(hers.event))

        self.assertEqual(self.sources(), (HAND, HAND, HAND))
        self.assertEqual(self.saved().assumptions, "")
