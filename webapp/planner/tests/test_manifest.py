"""The web app manifest and the icons that put the planner on a phone's Home Screen."""

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.test import TestCase
from django.urls import reverse
from PIL import Image


class ManifestTests(TestCase):
    def test_it_loads_signed_out(self) -> None:
        response = self.client.get("/planner/manifest.webmanifest")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "application/manifest+json")
        self.assertEqual(
            response.json(),
            {
                "name": "Babylon Planner",
                "short_name": "Planner",
                "id": "/planner/",
                "start_url": "/planner/",
                "scope": "/",
                "display": "standalone",
                "background_color": "#fdfdfb",
                "theme_color": "#fdfdfb",
                "icons": [
                    {"src": static("planner/images/icon-192.png"), "sizes": "192x192", "type": "image/png"},
                    {"src": static("planner/images/icon-512.png"), "sizes": "512x512", "type": "image/png"},
                ],
            },
        )

    def test_signing_in_from_the_start_page_leads_back_to_it(self) -> None:
        get_user_model().objects.create_superuser("u", password="p")
        login = f"{reverse('login')}?next=/planner/"

        self.assertRedirects(self.client.get("/planner/"), login)
        self.assertRedirects(self.client.post(login, {"username": "u", "password": "p"}), "/planner/")

    def test_the_icons_have_their_size_and_no_transparency(self) -> None:
        for name, size in (("icon-192", 192), ("icon-512", 512), ("apple-touch-icon", 180)):
            with self.subTest(icon=name):
                path = finders.find(f"planner/images/{name}.png")
                assert path is not None
                with Image.open(path) as icon:
                    self.assertEqual(icon.format, "PNG")
                    self.assertEqual(icon.size, (size, size))
                    self.assertFalse(icon.has_transparency_data)

    def test_planner_pages_name_the_app_and_its_icon(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

        page = self.client.get(reverse("planner:week"))

        icon = static("planner/images/apple-touch-icon.png")
        self.assertContains(page, f'<link rel="apple-touch-icon" href="{icon}" />')
        self.assertContains(page, '<meta name="apple-mobile-web-app-title" content="Planner" />')
        self.assertContains(page, '<meta name="theme-color" content="#fdfdfb" />')
