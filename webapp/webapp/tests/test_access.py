"""Who may open which app: each needs its permission, which a superuser has (`webapp.access`). Pages, the GraphQL API and the MCP tools all follow it."""

import json

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from webapp.access import can_open
from webapp.harness import api_token

APPS = ("library", "planner", "training", "lexicon", "herodotus")


def make_user(username: str, *permissions: str) -> User:
    """A plain account (not staff), granted `permissions` ("library.open_library")."""
    user = User.objects.create_user(username, password="pw")
    for name in permissions:
        app, codename = name.split(".")
        user.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=codename))
    return user


class CanOpenTests(TestCase):
    def test_a_plain_account_opens_nothing(self) -> None:
        user = make_user("guest")
        self.assertFalse(any(can_open(user, app) for app in APPS))

    def test_an_app_without_a_permission_is_open(self) -> None:
        self.assertTrue(can_open(make_user("guest"), "accounts"))

    def test_a_superuser_opens_everything(self) -> None:
        owner = User.objects.create_superuser("owner", password="pw")
        self.assertTrue(all(can_open(owner, app) for app in APPS))

    def test_a_granted_permission_opens_its_app(self) -> None:
        user = make_user("reader", "library.open_library")
        self.assertTrue(can_open(user, "library"))
        self.assertFalse(can_open(user, "planner"))


class PageTests(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"

    def test_a_plain_account_is_refused_every_app(self) -> None:
        self.client.force_login(make_user("guest"))

        pages = ("library:book_list", "library:library_cost_graph", "planner:series_list", "planner:week")
        for name in (*pages, "training:home", "training:plan", "training:muscles", "herodotus:timeline"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, "open to your account", status_code=403)
        self.assertContains(self.client.get(reverse("home")), "Nothing is open to your account yet.")

    def test_an_account_granted_training_opens_only_training(self) -> None:
        self.client.force_login(make_user("lifter", "training.open_training"))

        self.assertEqual(self.client.get(reverse("training:home")).status_code, 200)
        self.assertEqual(self.client.post(reverse("training:program_new"), {"name": "Mine"}).status_code, 302)
        self.assertEqual(self.client.get(reverse("library:book_list")).status_code, 403)
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'class="home-card"', count=1)
        self.assertContains(response, reverse("training:home"))
        self.assertNotContains(response, "Nothing is open")

    def test_writes_are_refused_too(self) -> None:
        self.client.force_login(make_user("guest"))

        self.assertEqual(self.client.post(reverse("library:list_create"), {"name": "Mine"}).status_code, 403)

    def test_home_lists_only_the_apps_one_may_open(self) -> None:
        self.client.force_login(make_user("reader", "library.open_library"))

        response = self.client.get(reverse("home"))

        self.assertContains(response, 'class="home-card"', count=1)
        self.assertContains(response, reverse("library:book_list"))
        self.assertNotContains(response, reverse("training:home"))
        self.assertNotContains(response, reverse("planner:series_list"))

    def test_a_granted_account_opens_that_app_only(self) -> None:
        self.client.force_login(make_user("reader", "library.open_library"))

        self.assertEqual(self.client.get(reverse("library:book_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("planner:series_list")).status_code, 403)
        self.assertContains(self.client.get(reverse("home")), 'class="home-card"', count=1)


class GraphQLTests(TestCase):
    QUERY = json.dumps({"query": "{ lists { name } }"})

    def post(self, token: str | None = None) -> int:
        headers = {"Authorization": f"Token {token}"} if token else {}
        url = reverse("library:graphql")
        return self.client.post(url, self.QUERY, content_type="application/json", headers=headers).status_code

    def test_a_plain_account_is_refused_with_a_session(self) -> None:
        self.client.force_login(make_user("guest"))
        self.assertEqual(self.post(), 403)

    def test_a_plain_account_is_refused_with_a_token(self) -> None:
        self.assertEqual(self.post(api_token(make_user("guest"))), 403)

    def test_opening_the_library_is_not_enough(self) -> None:
        self.assertEqual(self.post(api_token(make_user("reader", "library.open_library"))), 403)

    def test_an_account_granted_the_api_reads(self) -> None:
        user = make_user("reader", "library.open_library", "library.use_library_api")
        self.assertEqual(self.post(api_token(user)), 200)


class McpTests(TestCase):
    def tool_names(self, key: str) -> set[str]:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        response = self.client.post(
            "/library/mcp", body, content_type="application/json", HTTP_AUTHORIZATION=f"Token {key}"
        )
        return {tool["name"] for tool in response.json()["result"]["tools"]}

    def test_a_plain_account_gets_no_library_or_planner_tools(self) -> None:
        self.assertEqual(self.tool_names(api_token(make_user("guest"))), set())

    def test_a_granted_account_gets_that_apps_tools(self) -> None:
        names = self.tool_names(api_token(make_user("reader", "library.open_library")))

        self.assertIn("find", names)
        self.assertFalse(any(name.startswith("planner_") for name in names))

    def test_calling_a_tool_of_a_closed_app_is_refused(self) -> None:
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "find", "arguments": {}}}
        )
        key = api_token(make_user("guest"))
        response = self.client.post(
            "/library/mcp", body, content_type="application/json", HTTP_AUTHORIZATION=f"Token {key}"
        )

        self.assertTrue(response.json()["result"]["isError"])
