"""Herodotus is closed without `herodotus.open_herodotus`. The API needs checks of its own: Django REST Framework's
views skip the login and app-access middleware."""

from collections.abc import Iterable

from django.contrib.auth.models import Permission, User
from django.test import Client, TestCase
from django.urls import NoReverseMatch, reverse
from django.urls.resolvers import URLPattern, URLResolver
from rest_framework.test import APIClient

from herodotus import urls
from herodotus.models import Canvas, Event

METHODS = ("get", "post", "put", "patch", "delete")


def api_paths(event: Event, canvas: Canvas) -> set[str]:
    """Every API address, with real ids: a missing check would answer something else than 403."""

    def names(patterns: Iterable[object]) -> set[str]:
        found: set[str] = set()
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                found |= names(pattern.url_patterns)
            elif isinstance(pattern, URLPattern) and pattern.name:
                found.add(pattern.name)
        return found

    paths = set()
    for name in names(urls.urlpatterns) - {"timeline"}:
        pk = canvas.pk if name.startswith("canvas-") else event.pk
        for kwargs in ({}, {"pk": pk}, {"pk": pk, "canvas_id": canvas.pk}):
            try:
                paths.add(reverse(f"herodotus:{name}", kwargs=kwargs))
                break
            except NoReverseMatch:  # the next, longer set of arguments
                continue
        else:
            raise AssertionError(f"no address for {name}")
    return paths


class AccessTests(TestCase):
    def setUp(self) -> None:
        self.event = Event.objects.create(title="War", start_timestamp_iso="1914", end_timestamp_iso="1918")
        self.canvas = Canvas.objects.create(name="Wars")

    def assert_closed(self, client: Client) -> None:
        paths = api_paths(self.event, self.canvas)
        self.assertGreaterEqual(len(paths), 11)  # the root, three lists, three details and the four actions
        for path in sorted(paths):
            for method in METHODS:
                with self.subTest(path=path, method=method):
                    self.assertEqual(getattr(client, method)(path).status_code, 403)
        self.assertEqual((Event.objects.count(), Canvas.objects.count()), (1, 1))

    def test_a_visitor_is_sent_to_login_and_refused_by_the_api(self) -> None:
        page = reverse("herodotus:timeline")
        self.assertRedirects(self.client.get(page), f"{reverse('login')}?next={page}")
        self.assert_closed(self.client)

    def test_an_account_without_the_permission_is_refused(self) -> None:
        self.client.force_login(User.objects.create_user("guest", password="pw"))
        self.assertEqual(self.client.get(reverse("herodotus:timeline")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("home")), reverse("herodotus:timeline"))
        self.assert_closed(self.client)

    def test_the_permission_opens_the_page_and_the_api(self) -> None:
        user = User.objects.create_user("historian", password="pw")
        user.user_permissions.add(Permission.objects.get(codename="open_herodotus"))
        self.client.force_login(user)

        self.assertContains(self.client.get(reverse("home")), reverse("herodotus:timeline"))
        self.assertContains(
            self.client.get(reverse("herodotus:timeline")), f'data-default-canvas-id="{self.canvas.pk}"'
        )
        self.assertEqual(self.client.get(reverse("herodotus:event-list")).json()["count"], 1)
        self.assertEqual(self.client.delete(reverse("herodotus:event-detail", args=[self.event.pk])).status_code, 204)

    def test_a_change_needs_the_csrf_token(self) -> None:
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(User.objects.create_superuser("owner", password="pw"))
        self.assertEqual(client.delete(reverse("herodotus:event-detail", args=[self.event.pk])).status_code, 403)
