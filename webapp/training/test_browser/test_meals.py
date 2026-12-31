from datetime import timedelta
from uuid import uuid4

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from training.models import Meal, MealKey
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestFood(BrowserTestCase):
    @override_settings(OPENAI_API_KEY="")
    def test_mobile_meal(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:meals")))
        self.page.get_by_placeholder("What did you eat").fill("Омлет и хлеб")
        self.page.get_by_role("button", name="log", exact=True).click()
        expect(self.page.locator(".meal")).to_contain_text("Омлет и хлеб")
        self.page.get_by_role("button", name="Actions for the meal").click()
        self.page.get_by_role("button", name="edit", exact=True).click()
        self.page.locator(".meal [name=kcal]").fill("430")
        self.page.locator(".meal [name=protein]").fill("25")
        self.page.get_by_role("button", name="save", exact=True).click()
        expect(self.page.locator("h2.training-box-title")).to_contain_text("430 kcal")
        self.assertLessEqual(
            self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"),
            0,
        )
        self.assert_no_js_errors()

    @override_settings(OPENAI_API_KEY="")
    def test_an_earlier_day_is_logged_in_one_go_and_a_mistake_is_said_in_place(self) -> None:
        self.set_viewport("mobile")
        day = timezone.localdate() - timedelta(days=2)
        self.page.goto(self.url(f"{reverse('training:meals')}?day={day}"))
        self.page.get_by_placeholder("What did you eat").fill("Soup")
        self.page.get_by_label("Eaten").fill(f"{day}T12:00")
        self.page.get_by_label("kcal").fill("300")
        self.page.get_by_role("button", name="log", exact=True).click()
        expect(self.page.locator(".training-set-error")).to_contain_text("Enter both kcal and protein")
        expect(self.page.get_by_placeholder("What did you eat")).to_have_value("Soup")

        self.page.get_by_label("Protein (g)").fill("12")
        self.page.get_by_role("button", name="log", exact=True).click()

        expect(self.page.locator("h2.training-box-title")).to_contain_text("300 kcal")
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
        self.assert_accessible()

    @override_settings(OPENAI_API_KEY="test")
    def test_polling_preserves_the_next_note(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:meals")))
        self.page.get_by_placeholder("What did you eat").fill("Eggs")
        self.page.get_by_role("button", name="log", exact=True).click()
        expect(self.page.locator(".meal")).to_contain_text("estimating")
        self.page.get_by_placeholder("What did you eat").fill("Coffee")
        Meal.objects.of(self.user).filter(status="pending").update(kcal=150, protein=12, status="estimated")
        expect(self.page.locator("h2.training-box-title")).to_contain_text("150 kcal", timeout=9000)
        expect(self.page.get_by_placeholder("What did you eat")).to_have_value("Coffee")
        self.assert_no_js_errors()

    @override_settings(OPENAI_API_KEY="test")
    def test_polling_waits_while_another_meal_is_edited(self) -> None:
        now = timezone.now()
        Meal.objects.create(
            user=self.user, event=uuid4(), note="blurry", status="review", eaten=now - timedelta(seconds=5)
        )
        Meal.objects.create(user=self.user, event=uuid4(), note="eggs", status="pending", asked=now)
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:meals")))
        blurry = self.page.locator(".meal").nth(1)
        blurry.get_by_role("button", name="Actions for the meal").click()
        blurry.get_by_role("button", name="edit", exact=True).click()
        blurry.locator("textarea[name=note]").fill("One small apple")
        self.page.wait_for_timeout(4000)
        expect(blurry.locator("textarea[name=note]")).to_have_value("One small apple")
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
        blurry.get_by_role("button", name="save", exact=True).click()
        expect(self.page.locator("#meal-results")).to_contain_text("One small apple")
        self.assert_no_js_errors()

    def test_deleting_asks_first(self) -> None:
        Meal.objects.create(user=self.user, event=uuid4(), note="eggs")
        self.page.goto(self.url(reverse("training:meals")))
        self.page.get_by_role("button", name="Actions for the meal").click()
        self.page.once("dialog", lambda dialog: dialog.dismiss())
        self.page.get_by_role("button", name="delete", exact=True).click()
        self.assertTrue(Meal.objects.exists())
        self.page.once("dialog", lambda dialog: dialog.accept())
        self.page.get_by_role("button", name="delete", exact=True).click()
        expect(self.page.locator("#meal-results")).to_contain_text("Nothing logged")
        self.assert_no_js_errors()

    def test_reloading_keeps_the_new_key(self) -> None:
        self.page.goto(self.url(reverse("training:meals")))
        self.page.get_by_text("log by voice").click()
        self.page.get_by_text("create key").click()
        expect(self.page.locator("code").first).to_contain_text("meal_")
        issued = MealKey.objects.get().digest
        self.page.reload()
        expect(self.page.get_by_text("Copy this key")).to_have_count(0)
        self.assertEqual(MealKey.objects.get().digest, issued)

    @override_settings(OPENAI_API_KEY="")
    def test_a_recent_meal_is_repeated_with_a_change(self) -> None:
        self.set_viewport("mobile")
        now = timezone.now()
        Meal.objects.create(
            user=self.user,
            event=uuid4(),
            note="Porridge",
            eaten=now - timedelta(days=2),
            kcal=300,
            protein=12,
            source=Meal.Source.HAND,
        )
        self.page.goto(self.url(reverse("training:meals")))
        self.page.locator("summary", has_text="repeat a recent meal").click()
        self.page.get_by_role("link", name="Porridge").click()

        expect(self.page.get_by_placeholder("What did you eat")).to_have_value("Porridge")
        self.page.get_by_label("kcal").fill("350")
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
        self.assert_accessible()
        self.snap("repeat-meal")
        self.page.get_by_role("button", name="log", exact=True).click()

        expect(self.page.locator("h2.training-box-title")).to_contain_text("350 kcal · 12 g protein")
        self.assertEqual(Meal.objects.count(), 2)

        self.page.get_by_role("button", name="Actions for the meal").click()
        self.page.get_by_role("button", name="repeat today").click()
        expect(self.page.locator("#add-kcal")).to_have_value("350")
        self.assert_no_js_errors()
