from django.contrib.auth.models import User
from django.urls import reverse
from playwright.sync_api import expect

from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestPeople(BrowserTestCase):
    def test_a_person_with_single_permissions_open(self) -> None:
        ann = User.objects.create_user("ann")
        self.page.goto(self.url(reverse("admin:auth_user_change", args=[ann.pk])))
        self.page.get_by_text("Single permissions").click()
        expect(self.page.locator("select#id_user_permissions_from")).to_be_visible()
        self.assert_accessible()
        self.page.goto(self.url(reverse("admin:auth_user_changelist")))
        self.assert_accessible()
