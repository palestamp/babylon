from django.test import override_settings
from django.urls import reverse
from playwright.sync_api import expect

from training.models import Meal
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestFood(BrowserTestCase):
    @override_settings(OPENAI_API_KEY="")
    def test_mobile_meal(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:meals")))
        self.page.locator("[name=note]").fill("Омлет и хлеб")
        self.page.get_by_text("Log meal", exact=True).click()
        expect(self.page.locator("article")).to_contain_text("Омлет и хлеб")
        self.page.get_by_text("Edit or delete").click()
        self.page.locator("[name=kcal]").fill("430")
        self.page.locator("[name=protein]").fill("25")
        self.page.get_by_text("Save", exact=True).click()
        expect(self.page.locator("h2.training-box-title")).to_contain_text("430 kcal")
        self.assertLessEqual(
            self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"),
            0,
        )
        self.assert_no_js_errors()

    @override_settings(OPENAI_API_KEY="test")
    def test_polling_preserves_the_next_note(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("training:meals")))
        self.page.locator("[name=note]").fill("Eggs")
        self.page.get_by_text("Log with AI", exact=True).click()
        expect(self.page.locator("article")).to_contain_text("Estimating")
        self.page.locator("[name=note]").fill("Coffee")
        Meal.objects.of(self.user).filter(status="pending").update(kcal=150, protein=12, status="estimated")
        expect(self.page.locator("h2.training-box-title")).to_contain_text("150 kcal", timeout=9000)
        expect(self.page.locator("[name=note]")).to_have_value("Coffee")
        self.assert_no_js_errors()
