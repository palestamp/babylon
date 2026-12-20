import re
from datetime import timedelta

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from library.models import ApiToken

ADD = reverse("admin:library_apitoken_add")
LIST = reverse("admin:library_apitoken_changelist")


class ApiTokenAdminTests(TestCase):
    def setUp(self) -> None:
        self.owner = get_user_model().objects.create_superuser("owner", password="p")
        self.client.force_login(self.owner)

    def make(self, days: str = "") -> str:
        """The key of a new token, read off the page that shows it."""
        response = self.client.post(ADD, {"user": self.owner.pk, "expires_in_days": days})
        self.assertEqual(response.status_code, 200)
        found = re.search(r"<code>([0-9a-f]{40})</code>", response.content.decode())
        assert found is not None
        self.assertNotIn(found[1], str(response.cookies))
        return found[1]

    def test_a_new_token_works_and_its_key_shows_once(self) -> None:
        key = self.make()

        self.assertEqual(ApiToken.authenticate(key), self.owner)
        self.assertIsNone(ApiToken.objects.get().expires_at)
        self.assertNotContains(self.client.get(LIST), key)
        entry = LogEntry.objects.get()
        self.assertNotIn(key, entry.object_repr + entry.change_message)

    def test_it_opens_the_api_until_it_is_revoked(self) -> None:
        headers = {"Authorization": f"Token {self.make()}"}
        url, query = reverse("library:graphql"), {"query": "{ books(limit: 1) { id } }"}
        self.client.logout()
        self.assertEqual(
            self.client.post(url, query, content_type="application/json", headers=headers).json(),
            {"data": {"books": []}},
        )

        self.client.force_login(self.owner)
        data = {"action": "revoke", "_selected_action": [ApiToken.objects.get().pk]}
        self.assertContains(self.client.post(LIST, data, follow=True), "Revoked 1 token.")

        self.client.logout()
        refused = self.client.post(url, query, content_type="application/json", headers=headers)
        self.assertNotIn("books", str(refused.content))

    def test_it_may_expire(self) -> None:
        self.make("30")

        expires = ApiToken.objects.get().expires_at
        assert expires is not None
        self.assertAlmostEqual(expires, timezone.now() + timedelta(days=30), delta=timedelta(minutes=1))
        self.assertContains(self.client.get(LIST), "works")
        ApiToken.objects.update(expires_at=timezone.now())
        self.assertContains(self.client.get(LIST), "expired")

    def test_tokens_are_not_changed(self) -> None:
        self.make()
        change = reverse("admin:library_apitoken_change", args=[ApiToken.objects.get().pk])
        self.assertEqual(self.client.get(change).status_code, 403)
