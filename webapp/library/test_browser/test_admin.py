from django.urls import reverse
from playwright.sync_api import expect

from library.models import ApiToken
from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestApiTokens(BrowserTestCase):
    def test_make_one_with_a_double_click_and_revoke_it_on_a_phone(self) -> None:
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("admin:library_apitoken_add")))
        self.assert_accessible()
        self.page.get_by_label("Person").select_option(str(self.user.pk))
        self.page.get_by_label("Purpose").fill("backup")
        self.page.locator("input[name=_save]").dblclick()

        expect(self.page.locator("code")).to_have_count(1)
        token = ApiToken.objects.get()
        self.assertEqual(ApiToken.hash_key(self.page.locator("code").inner_text()), token.key_hash)
        self.assert_accessible()

        self.page.get_by_role("link", name="I have copied it").click()
        self.assert_accessible()
        revoke = self.page.get_by_role("link", name=f"Revoke {token.label}")
        revoke.click()
        self.page.get_by_role("link", name="Cancel").click()
        revoke.click()
        self.page.get_by_role("button", name="Revoke").click()

        expect(self.page.locator(".messagelist")).to_contain_text(f"Revoked {token.label}")
        self.assertFalse(ApiToken.objects.exists())
        self.assert_no_js_errors()
