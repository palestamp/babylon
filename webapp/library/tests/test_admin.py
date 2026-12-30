import re
from datetime import timedelta
from typing import Any

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from library.models import ApiToken

ADD = reverse("admin:library_apitoken_add")
LIST = reverse("admin:library_apitoken_changelist")


class ApiTokenAdminTests(TestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_superuser("owner", password="p")
        self.client.force_login(self.owner)

    def send(self, days: str = "", purpose: str = "backup", user: User | None = None) -> Any:
        data = {"user": (user or self.owner).pk, "purpose": purpose, "expires_in_days": days}
        return self.client.post(ADD, data)

    def make(self, days: str = "") -> str:
        """The key of a new token, read off the page that shows it."""
        response = self.send(days)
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
        token = ApiToken.objects.get()
        kept, _ = ApiToken.issue(self.owner, purpose="other")
        revoke = reverse("admin:library_apitoken_delete", args=[token.pk])
        self.assertContains(self.client.get(LIST), f'href="{revoke}"')
        self.assertContains(self.client.get(revoke), f"#{token.pk} · backup, token of owner")
        self.assertEqual(ApiToken.objects.count(), 2)  # it only asked

        page = self.client.post(revoke, {"post": "yes"}, follow=True)

        self.assertRedirects(page, LIST)
        self.assertContains(page, f"Revoked #{token.pk} · backup, token of owner.")
        self.assertEqual(ApiToken.objects.get(), kept)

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

    def test_the_same_form_twice_makes_one_token(self) -> None:
        self.make()
        token = ApiToken.objects.get()

        for purpose in ("backup", " Backup "):
            again = self.send(purpose=purpose)
            self.assertContains(again, f"owner already has a working token for this: #{token.pk}, made")
        self.assertEqual(ApiToken.objects.get(), token)

        ann = User.objects.create_user("ann")
        self.assertContains(self.send(user=ann), "<code>")  # another person's
        self.assertContains(self.send(purpose="phone"), "<code>")
        ApiToken.objects.filter(pk=token.pk).update(expires_at=timezone.now())
        self.assertContains(self.send(), "<code>")  # it no longer works

    def test_the_person_and_the_purpose_have_to_be_given(self) -> None:
        form = self.client.get(ADD)
        self.assertContains(form, '<option value="" selected>Choose a person</option>', html=True)

        page = self.client.post(ADD, {"user": "", "purpose": " ", "expires_in_days": ""})

        self.assertContains(page, "This field is required.", count=2)
        self.assertFalse(ApiToken.objects.exists())

    def test_the_form_says_what_a_token_opens_as_the_endpoints_do(self) -> None:
        def person(name: str, *permissions: str) -> User:
            user = User.objects.create_user(name)
            user.user_permissions.set(Permission.objects.filter(codename__in=permissions))
            return user

        people = {
            person("nobody"): "nothing",
            person("lifter", "open_training"): "MCP (training)",
            person("visitor", "open_library"): "MCP (library)",
            person("scripter", "open_library", "use_library_api"): "GraphQL and MCP (library)",
            self.owner: "GraphQL and MCP (library, planner, training)",
        }
        form = self.client.get(ADD)
        for user, opens in people.items():
            with self.subTest(user=user):
                self.assertContains(form, f"{user}: opens {opens}<")
                _, key = ApiToken.issue(user)
                answer = Client().post(
                    reverse("library:graphql"),
                    {"query": "{ books(limit: 1) { id } }"},
                    content_type="application/json",
                    headers={"Authorization": f"Token {key}"},
                )
                self.assertEqual(answer.status_code, 200 if "GraphQL" in opens else 403)

        shown = self.send(user=User.objects.get(username="lifter"), days="30")
        self.assertContains(shown, "<dd>lifter</dd>")
        self.assertContains(shown, "<dd>MCP (training)</dd>")
        self.assertContains(shown, "Token #")

    def test_tokens_from_before_are_told_apart_by_number(self) -> None:
        first, _ = ApiToken.issue(self.owner)
        second, _ = ApiToken.issue(self.owner)
        page = self.client.get(LIST)
        for token in (first, second):
            self.assertContains(page, f'<td role="cell" class="field-name">#{token.pk}</td>')

    def test_tokens_are_not_changed(self) -> None:
        self.make()
        change = reverse("admin:library_apitoken_change", args=[ApiToken.objects.get().pk])
        self.assertEqual(self.client.get(change).status_code, 403)
