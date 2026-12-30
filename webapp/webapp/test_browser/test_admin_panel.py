from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone
from oauth2_provider.models import AccessToken, RefreshToken, get_application_model
from playwright.sync_api import Locator, expect

from webapp.admin_panel.site import SECTIONS
from webapp.harness import BrowserTestCase, api_token, browser_test
from webapp.mcp_server.clients import live_logins, new_client

PAGES = [
    reverse("admin:index"),
    *(reverse(f"admin:{label.lower().replace('.', '_')}_changelist") for label in SECTIONS),
    reverse("admin:auth_user_add"),
    reverse("admin:library_apitoken_add"),
    reverse("admin:oauth2_provider_application_add"),
]


NARROW = (320, 390, 768)


@browser_test
class TestAdminPanel(BrowserTestCase):
    def test_add_a_person_with_a_role(self) -> None:
        # A live-server test case empties the database between tests, which removes the roles the
        # migrations made once another browser test has run first: bring one's own.
        Group.objects.create(name="Panel test role")
        self.page.goto(self.url(reverse("home")))
        self.page.click("text=admin")
        self.page.click(".panel-tabs >> text=people")
        self.page.click("text=Add person")
        self.page.fill("#id_username", "ann")
        self.page.fill("#id_password1", "correct horse battery")
        self.page.fill("#id_password2", "correct horse battery")
        self.page.check("label:has-text('Panel test role') input")
        self.page.click("input[name=_save]")
        self.page.wait_for_selector(".messagelist")

        self.assertEqual([group.name for group in User.objects.get(username="ann").groups.all()], ["Panel test role"])
        self.assert_no_js_errors()

    def test_no_page_is_wider_than_a_phone(self) -> None:
        self.set_viewport("mobile")
        for path in [*PAGES, reverse("admin:auth_user_change", args=[self.user.pk])]:
            with self.subTest(path=path):
                self.page.goto(self.url(path))
                wide = "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                self.assertLessEqual(self.page.evaluate(wide), 0)

    def test_a_phone_says_which_section_is_open_and_its_menu_works_by_keyboard(self) -> None:
        tokens = reverse("admin:library_apitoken_changelist")
        for width in (320, 390):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 800})
                self.page.goto(self.url(tokens))
                menu = self.page.locator(".panel-menu summary")
                expect(menu).to_have_text("API tokens")
                expect(menu).to_be_in_viewport(ratio=1)
                expect(self.page.locator(".panel-tabs")).to_be_hidden()

                people = self.page.get_by_role("link", name="people", exact=True)
                expect(people).to_be_hidden()
                self.tab_to(menu)
                self.page.keyboard.press("Enter")
                expect(people).to_be_visible()
                self.tab_to(people)
                self.page.keyboard.press("Enter")
                self.page.wait_for_url("**/auth/user/")
                expect(menu).to_have_text("people")

        self.page.goto(self.url(reverse("admin:password_change")))
        expect(self.page.locator(".panel-menu summary")).to_have_text("sections")

    def test_a_tablet_sees_every_tab(self) -> None:
        self.set_viewport("tablet")
        self.page.goto(self.url(reverse("admin:training_mealestimate_changelist")))
        expect(self.page.locator(".panel-menu")).to_be_hidden()
        for tab in self.page.locator(".panel-tabs a").all():
            expect(tab).to_be_in_viewport(ratio=1)

    def test_disconnect_one_person_on_a_phone(self) -> None:
        client = new_client("Claude")
        client.save()
        access = AccessToken.objects.create(
            user=self.user, application=client, token="a", expires=timezone.now(), scope="library:read planner:write"
        )
        RefreshToken.objects.create(user=self.user, application=client, token="r", access_token=access)
        self.set_viewport("mobile")
        self.page.goto(self.url(reverse("admin:oauth2_provider_application_changelist")))
        self.page.locator(".logins").get_by_role("link", name=self.user.get_username()).click()
        expect(self.page.get_by_text("works now: library:read, planner:write")).to_be_visible()
        self.assert_accessible()

        self.page.get_by_role("link", name="Disconnect from Claude").click()
        self.assert_accessible()
        self.page.get_by_role("link", name="Cancel").click()
        self.assertTrue(live_logins().exists())
        self.page.get_by_role("link", name="Disconnect from Claude").click()
        self.page.get_by_role("button", name="Disconnect").click()

        expect(self.page.locator(".messagelist")).to_contain_text("from Claude.")
        self.assertFalse(live_logins().exists())

    def test_lists_never_scroll_sideways(self) -> None:
        api_token(self.user)
        get_application_model().objects.create(
            name="Claude " * 10,
            client_type="confidential",
            authorization_grant_type="authorization-code",
            redirect_uris="https://claude.ai/api/mcp/auth_callback",
        )
        lists = [reverse(f"admin:{name}_changelist") for name in ("auth_user", "library_apitoken")]
        lists.append(reverse("admin:oauth2_provider_application_changelist"))
        for width in (*NARROW, 1079, 1080):
            self.page.set_viewport_size({"width": width, "height": 800})
            for path in lists:
                with self.subTest(width=width, path=path):
                    self.page.goto(self.url(path))
                    wide = "box => box.scrollWidth - box.clientWidth"
                    self.assertLessEqual(self.page.locator(".results").evaluate(wide), 0)
            self.assert_accessible()

    def tab_to(self, target: Locator) -> None:
        """Press Tab until it has the focus, and see that this shows."""
        for _ in range(30):
            self.page.keyboard.press("Tab")
            if target.evaluate("element => element === document.activeElement"):
                break
        expect(target).to_be_focused()
        self.assertNotEqual(target.evaluate("element => getComputedStyle(element).outlineStyle"), "none")
