from decimal import Decimal

from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from training.models import MealEstimate
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestSpending(BrowserTestCase):
    def test_on_a_phone(self) -> None:
        MealEstimate.objects.create(user=self.user, requested_at=timezone.now(), cost=Decimal("0.01"))
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("admin:training_mealestimate_changelist")))

        expect(self.page.get_by_text("$0.0100 known, 1 estimate")).to_be_visible()
        expect(self.page.get_by_text("By user")).to_be_visible()
        expect(self.page.locator("td.field-spent")).to_be_in_viewport()
        expect(self.page.locator(".spending table")).to_be_hidden()
        self.page.locator(".spending summary").click()
        expect(self.page.locator(".spending table")).to_be_visible()
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - window.innerWidth"), 0)
        self.assert_accessible()
