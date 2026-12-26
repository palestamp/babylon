"""The project shell: Home, the header every app shares, and what the shared templates may load."""

import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse


class HomeTests(TestCase):
    def test_anonymous_visitors_are_sent_to_login(self) -> None:
        response = self.client.get(reverse("home"))

        self.assertRedirects(response, f"{reverse('login')}?next=/")

    def test_home_has_a_card_for_each_app(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("reader", password="pw"))

        response = self.client.get(reverse("home"))

        self.assertContains(response, "Hi reader")
        self.assertContains(response, reverse("library:book_list"))
        self.assertContains(response, f'href="{reverse("planner:week")}"')
        self.assertContains(response, reverse("training:home"))
        self.assertContains(response, "<strong>Library</strong>")
        self.assertContains(response, "<strong>Planner</strong>")
        self.assertContains(response, "<strong>Training</strong>")
        self.assertContains(response, reverse("lexicon:index"))
        self.assertContains(response, "<strong>Lexicon</strong>")
        self.assertContains(response, f'href="{reverse("herodotus:timeline")}"')
        self.assertContains(response, "<strong>Herodotus</strong>")
        self.assertContains(response, "<strong>Admin</strong>")
        self.assertContains(response, reverse("admin:index"))
        self.assertContains(response, 'class="home-card"', count=6)

    def test_only_superusers_get_the_admin_card(self) -> None:
        self.client.force_login(get_user_model().objects.create_user("reader", password="pw"))

        response = self.client.get(reverse("home"))

        self.assertNotContains(response, "<strong>Admin</strong>")
        self.assertNotContains(response, reverse("admin:index"))

    def test_other_pages_still_require_login(self) -> None:
        self.assertEqual(self.client.get(reverse("home")).status_code, 302)


class HeaderTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("reader", password="pw"))

    def test_each_app_title_leads_home(self) -> None:
        for name in ("library:book_list", "planner:series_list", "training:home", "herodotus:timeline"):
            with self.subTest(page=name):
                self.assertContains(self.client.get(reverse(name)), f'<a href="{reverse("home")}" title="home">')

    def test_the_apps_do_not_show_each_others_tabs(self) -> None:
        library = self.client.get(reverse("library:book_list"))
        planner = self.client.get(reverse("planner:series_list"))

        self.assertNotContains(library, f'href="{reverse("planner:series_list")}"')
        self.assertNotContains(planner, f'href="{reverse("library:book_list")}"')
        self.assertContains(planner, f'href="{reverse("planner:week")}"')

    def test_training_shows_only_its_own_tabs(self) -> None:
        training = self.client.get(reverse("training:home"))

        self.assertContains(training, f'href="{reverse("training:home")}"')
        self.assertNotContains(training, f'href="{reverse("planner:series_list")}"')
        self.assertNotContains(training, f'href="{reverse("library:book_list")}"')

    def test_only_planner_pages_load_the_planner_stylesheet(self) -> None:
        sheet = "planner/css/planner.css"

        self.assertContains(self.client.get(reverse("planner:series_list")), sheet)
        self.assertNotContains(self.client.get(reverse("library:book_list")), sheet)

    def test_only_planner_pages_link_the_planner_manifest(self) -> None:
        manifest = f'<link rel="manifest" href="{reverse("planner:manifest")}" />'

        for name in ("planner:week", "planner:series_list", "planner:settings"):
            with self.subTest(page=name):
                self.assertContains(self.client.get(reverse(name)), manifest)
        others = [reverse(name) for name in ("home", "library:book_list", "training:home", "herodotus:timeline")]
        for path in (*others, reverse("lexicon:saved", args=("dutch",))):
            with self.subTest(page=path):
                page = self.client.get(path)
                self.assertNotContains(page, 'rel="manifest"')
                self.assertNotContains(page, "apple-touch-icon")

    def test_only_herodotus_loads_its_page_bundle(self) -> None:
        timeline = self.client.get(reverse("herodotus:timeline"))

        for file in ("herodotus/timeline.css", "herodotus/timeline.js"):
            self.assertContains(timeline, file)
            self.assertNotContains(self.client.get(reverse("library:book_list")), file)

    def test_only_training_pages_load_the_training_stylesheet(self) -> None:
        sheet = "training/css/training.css"

        self.assertContains(self.client.get(reverse("training:home")), sheet)
        self.assertNotContains(self.client.get(reverse("planner:series_list")), sheet)
        self.assertNotContains(self.client.get(reverse("library:book_list")), sheet)


class SharedAssetsTests(SimpleTestCase):
    def test_templates_load_no_remote_scripts(self) -> None:
        """Front-end libraries are vendored (see the VERSIONS.md next to them), never loaded from a CDN."""
        remote = re.compile(r"<(?:script|link)\b[^>]*\b(?:src|href)=[\"']?(?:https?:)?//", re.I)
        base = Path(settings.BASE_DIR)
        offenders = [
            str(path.relative_to(base))
            for folder in (
                base / "webapp/templates",
                base / "library/templates",
                base / "planner/templates",
                base / "training/templates",
                base / "herodotus/templates",
            )
            for path in folder.rglob("*.html")
            if remote.search(path.read_text())
        ]
        self.assertEqual(offenders, [])

    def test_the_shared_files_live_in_the_project(self) -> None:
        shared = Path(settings.BASE_DIR) / "webapp/static/webapp"
        for name in (
            "css/site.css",
            "css/home.css",
            "css/feedback.css",
            "js/htmx.min.js",
            "js/alpine.min.js",
            "images/favicon.ico",
        ):
            self.assertTrue((shared / name).is_file(), name)
