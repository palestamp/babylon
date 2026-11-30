from django.urls import reverse

from webapp.harness import BrowserTestCase, browser_test


@browser_test
class TestShell(BrowserTestCase):
    def test_the_title_leads_home_and_home_links_to_both_apps(self) -> None:
        self.page.goto(self.url(reverse("library:book_list")))
        self.page.click("h2.site-title a")
        self.assertEqual(self.page.url, self.url(reverse("home")))

        self.page.click(".home-card >> text=Planner")
        self.assertEqual(self.page.url, self.url(reverse("planner:agenda")))
        self.page.click("h2.site-title a")
        self.page.click(".home-card >> text=Library")
        self.assertEqual(self.page.url, self.url(reverse("library:book_list")))

    def test_the_planner_has_its_own_tabs(self) -> None:
        for name, tab in (("planner:agenda", "agenda"), ("planner:week", "week"), ("planner:settings", "settings")):
            with self.subTest(page=name):
                self.page.goto(self.url(reverse(name)))
                self.assertEqual(self.page.locator("ul.nav.nav-tabs a.active").inner_text(), tab)
