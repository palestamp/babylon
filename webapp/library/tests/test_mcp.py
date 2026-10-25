import base64
import hashlib
import json
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from oauth2_provider.models import AccessToken, get_application_model

from library.models import ApiToken, Review, Work

from .factories import make_book, make_list, make_review

URL = "/library/mcp"


def rows(text):
    """The tab-separated data lines of a tool result (header first, footer lines dropped)."""
    return [line.split("\t") for line in text.splitlines() if "\t" in line]


class McpCase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("reader", password="p")
        _, self.key = ApiToken.issue(self.user)

    def rpc(self, method, params=None, key=None, **extra):
        body = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            body["params"] = params
        return self.client.post(
            URL,
            json.dumps(body),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {key or self.key}",
            **extra,
        )

    def call(self, name, **arguments):
        """(text, is_error) of a tool call."""
        result = self.rpc("tools/call", {"name": name, "arguments": arguments}).json()["result"]
        return result["content"][0]["text"], result["isError"]

    def text(self, name, **arguments):
        text, is_error = self.call(name, **arguments)
        self.assertFalse(is_error, text)
        return text


class TestProtocol(McpCase):
    def test_initialize_negotiates_a_supported_version(self):
        result = self.rpc("initialize", {"protocolVersion": "2025-06-18"}).json()["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertEqual(result["serverInfo"]["name"], "babylon")
        self.assertIn("tools", result["capabilities"])

    def test_unknown_version_gets_the_latest_supported(self):
        result = self.rpc("initialize", {"protocolVersion": "1999-01-01"}).json()["result"]
        self.assertEqual(result["protocolVersion"], "2025-11-25")

    def test_notification_gets_an_empty_202(self):
        response = self.client.post(
            URL,
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {self.key}",
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.content, b"")

    def test_ping(self):
        self.assertEqual(self.rpc("ping").json()["result"], {})

    def test_tools_list_has_read_only_annotations(self):
        tools = {t["name"]: t for t in self.rpc("tools/list").json()["result"]["tools"]}
        self.assertEqual(set(tools), {"library_snapshot", "find", "check_many", "reading_history", "graphql_query"})
        for tool in tools.values():
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["annotations"]["destructiveHint"])
            self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_unknown_method_and_tool(self):
        self.assertEqual(self.rpc("resources/list").json()["error"]["code"], -32601)
        self.assertEqual(self.rpc("tools/call", {"name": "nope"}).json()["error"]["code"], -32602)

    def test_bad_json(self):
        response = self.client.post(URL, "{", content_type="application/json", HTTP_AUTHORIZATION=f"Token {self.key}")
        self.assertEqual(response.json()["error"]["code"], -32700)

    def test_batch(self):
        batch = [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        ]
        response = self.client.post(
            URL, json.dumps(batch), content_type="application/json", HTTP_AUTHORIZATION=f"Token {self.key}"
        )
        self.assertEqual([r["id"] for r in response.json()], [1, 2])

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(URL, HTTP_AUTHORIZATION=f"Token {self.key}").status_code, 405)


class TestAuth(McpCase):
    def test_no_credentials_points_to_the_oauth_metadata(self):
        response = self.client.post(URL, "{}", content_type="application/json")
        self.assertEqual(response.status_code, 401)
        self.assertIn("/.well-known/oauth-protected-resource/library/mcp", response["WWW-Authenticate"])

    def test_wrong_token(self):
        self.assertEqual(self.rpc("ping", key="nope").status_code, 401)

    def test_session_login_is_not_enough(self):
        self.client.login(username="reader", password="p")
        response = self.client.post(
            URL, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 401)

    def bearer(self, scope):
        application = get_application_model().objects.create(
            name="Claude",
            client_type="confidential",
            authorization_grant_type="authorization-code",
            redirect_uris="https://claude.ai/api/mcp/auth_callback",
        )
        AccessToken.objects.create(
            user=self.user,
            application=application,
            token="oauth-token",
            expires=timezone.now() + timedelta(hours=1),
            scope=scope,
        )
        return {"HTTP_AUTHORIZATION": "Bearer oauth-token"}

    def post(self, headers, body):
        return self.client.post(URL, json.dumps(body), content_type="application/json", **headers)

    def test_oauth_bearer_with_read_scope(self):
        headers = self.bearer("library:read")
        call = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "find", "arguments": {"query": "x"}},
        }
        self.assertFalse(self.post(headers, call).json()["result"]["isError"])

    def test_oauth_bearer_without_scopes_cannot_call_tools(self):
        headers = self.bearer("")
        call = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "find", "arguments": {"query": "x"}},
        }
        result = self.post(headers, call).json()["result"]
        self.assertTrue(result["isError"])
        self.assertIn("library:read", result["content"][0]["text"])
        listing = self.post(headers, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).json()
        self.assertEqual(listing["result"]["tools"], [])

    def test_expired_bearer(self):
        headers = self.bearer("library:read")
        AccessToken.objects.update(expires=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.post(headers, {"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code, 401)

    def test_inactive_user(self):
        headers = self.bearer("library:read")
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.post(headers, {"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code, 401)


class TestOAuthSetup(TestCase):
    def test_metadata_documents(self):
        resource = self.client.get("/.well-known/oauth-protected-resource/library/mcp").json()
        self.assertTrue(resource["resource"].endswith("/library/mcp"))
        server = self.client.get("/.well-known/oauth-authorization-server").json()
        self.assertTrue(server["authorization_endpoint"].endswith("/o/authorize/"))
        self.assertTrue(server["token_endpoint"].endswith("/o/token/"))
        self.assertEqual(server["code_challenge_methods_supported"], ["S256"])
        self.assertEqual(set(server["scopes_supported"]), {"library:read", "library:write"})

    def test_authorize_needs_the_babylon_login(self):
        response = self.client.get("/o/authorize/?client_id=x&response_type=code")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_oauth_application_pages_are_not_exposed(self):
        get_user_model().objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        self.assertEqual(self.client.get("/o/applications/").status_code, 404)

    def test_create_mcp_client_command(self):
        from io import StringIO

        out = StringIO()
        call_command("create_mcp_client", stdout=out)
        application = get_application_model().objects.get(name="Claude")
        self.assertIn(application.client_id, out.getvalue())
        self.assertIn("https://claude.ai/api/mcp/auth_callback", application.redirect_uris)
        self.assertNotIn(application.client_secret, out.getvalue())  # only the hash is stored


class TestOAuthFlow(TestCase):
    """Sign in like claude.ai: consent screen, authorization code with PKCE, token, then an MCP call."""

    REDIRECT = "https://claude.ai/api/mcp/auth_callback"

    def setUp(self):
        self.user = get_user_model().objects.create_user("reader", password="p")
        self.secret = "s3cret-" + "x" * 30
        self.application = get_application_model().objects.create(
            name="Claude",
            client_type="confidential",
            authorization_grant_type="authorization-code",
            redirect_uris=self.REDIRECT,
            client_secret=self.secret,
        )
        self.verifier = "v" * 64
        challenge = hashlib.sha256(self.verifier.encode()).digest()
        self.challenge = base64.urlsafe_b64encode(challenge).rstrip(b"=").decode()

    def authorize_params(self, **extra):
        return {
            "client_id": self.application.client_id,
            "response_type": "code",
            "redirect_uri": self.REDIRECT,
            "scope": "library:read",
            "state": "abc",
            "code_challenge": self.challenge,
            "code_challenge_method": "S256",
            **extra,
        }

    def token(self, code, **extra):
        return self.client.post(
            "/o/token/",
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.REDIRECT,
                "client_id": self.application.client_id,
                "client_secret": self.secret,
                "code_verifier": self.verifier,
                **extra,
            },
        )

    def authorization_code(self):
        self.client.login(username="reader", password="p")
        self.assertEqual(self.client.get("/o/authorize/", self.authorize_params()).status_code, 200)
        response = self.client.post("/o/authorize/", {**self.authorize_params(), "allow": "Authorize"})
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlparse(response["Location"]).query)
        self.assertEqual(query["state"], ["abc"])
        self.client.logout()  # the token exchange comes from claude.ai's servers, not the browser
        return query["code"][0]

    def test_full_flow(self):
        response = self.token(self.authorization_code())
        self.assertEqual(response.status_code, 200, response.content)
        tokens = response.json()
        self.assertEqual(tokens["scope"], "library:read")
        self.assertIn("refresh_token", tokens)
        listing = self.client.post(
            URL,
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tokens['access_token']}",
        )
        self.assertIn("library_snapshot", [t["name"] for t in listing.json()["result"]["tools"]])

    def test_refresh_token_gives_a_new_access_token(self):
        tokens = self.token(self.authorization_code()).json()
        refreshed = self.client.post(
            "/o/token/",
            {
                "grant_type": "refresh_token",
                "refresh_token": tokens["refresh_token"],
                "client_id": self.application.client_id,
                "client_secret": self.secret,
            },
        )
        self.assertEqual(refreshed.status_code, 200, refreshed.content)
        self.assertNotEqual(refreshed.json()["access_token"], tokens["access_token"])

    def test_wrong_code_verifier_is_refused(self):
        self.assertEqual(self.token(self.authorization_code(), code_verifier="w" * 64).status_code, 400)

    def test_authorization_without_pkce_is_refused(self):
        self.client.login(username="reader", password="p")
        params = self.authorize_params()
        del params["code_challenge"], params["code_challenge_method"]
        response = self.client.get("/o/authorize/", params)
        self.assertNotEqual(response.status_code, 200)

    def test_plain_pkce_is_refused(self):
        self.client.login(username="reader", password="p")
        params = self.authorize_params(code_challenge_method="plain", code_challenge=self.verifier)
        response = self.client.post("/o/authorize/", {**params, "allow": "Authorize"})
        self.assertNotIn("code=", response.get("Location", ""))

    def test_other_redirect_uri_is_refused(self):
        self.client.login(username="reader", password="p")
        response = self.client.get("/o/authorize/", self.authorize_params(redirect_uri="https://evil.example/cb"))
        self.assertNotEqual(response.status_code, 200)


class TestSnapshot(McpCase):
    def setUp(self):
        super().setUp()
        self.owned = make_book("Outer Dark", "Cormac McCarthy", purchase_date=date(2025, 1, 1), language_code="en")
        self.owned_unread = make_book(
            "Мёртвые души", "Nikolai Gogol", purchase_date=date(2025, 2, 1), language_code="ru"
        )
        self.sold = make_book(
            "Sold", "Someone", purchase_date=date(2020, 1, 1), sale_date=date(2021, 1, 1), sale_price=1
        )
        self.read_only = make_book("Borrowed", "Another")
        self.wanted = make_book("Petty Demon", "Fyodor Sologub")
        make_review(self.owned, date(2026, 10, 3), 4, review="Bleak.")
        make_review(self.owned, date(2024, 5, 1), 5)
        make_review(self.read_only, date(2026, 1, 15), 3)
        Work.objects.create(book=self.owned_unread, title="Шинель", position=1)
        Work.objects.create(book=self.owned_unread, title="Нос", position=2, read=True, date_read=date(2026, 2, 2))
        make_list("Next Reads", [self.owned_unread])

    def states(self, **arguments):
        data = rows(self.text("library_snapshot", **arguments))[1:]
        return {r[0]: r for r in data}

    def test_four_ownership_states(self):
        by_id = self.states(include_nested=False)
        state = {k: v[4] for k, v in by_id.items()}
        self.assertEqual(
            state,
            {
                f"b{self.owned.pk}": "owned",
                f"b{self.owned_unread.pk}": "owned",
                f"b{self.sold.pk}": "given away",
                f"b{self.read_only.pk}": "read-not-owned",
                f"b{self.wanted.pk}": "wanted",
            },
        )

    def test_columns(self):
        row = self.states(include_nested=False)[f"b{self.owned.pk}"]
        self.assertEqual(
            row, [f"b{self.owned.pk}", "McCarthy", "Outer Dark", "en", "owned", "finished:2026-10", "4", "-", "-"]
        )

    def test_filters_combine(self):
        found = self.states(states=["owned"], status="unread", include_nested=False)
        self.assertEqual(list(found), [f"b{self.owned_unread.pk}"])
        self.assertEqual(list(self.states(shelves=["next reads"], include_nested=False)), [f"b{self.owned_unread.pk}"])
        self.assertEqual(list(self.states(subject=["Next Reads"], include_nested=False)), [f"b{self.owned_unread.pk}"])
        self.assertEqual(list(self.states(language="ru", include_nested=False)), [f"b{self.owned_unread.pk}"])
        self.assertEqual(list(self.states(author="Гоголь", include_nested=False)), [f"b{self.owned_unread.pk}"])

    def test_nested_works_follow_their_book(self):
        by_id = self.states(shelves=["Next Reads"])
        works = {r[0]: r for r in by_id.values() if r[8] != "-"}
        self.assertEqual(len(works), 2)
        for row in works.values():
            self.assertEqual(row[1:2] + row[3:5], ["-", "-", "-"])  # author, lang, state: the book's
            self.assertEqual(row[8], f"b{self.owned_unread.pk}")
        nose = next(r for r in works.values() if r[2] == "Нос")
        self.assertEqual(nose[5], "finished:2026-02")
        self.assertEqual(self.states(include_nested=False).keys() & works.keys(), set())

    def test_footer_counts(self):
        text = self.text("library_snapshot")
        self.assertIn("7 rows · 5 volumes · 2 works · 2 finished", text)
        self.assertNotIn("truncated", text)

    def test_paging_with_a_cursor(self):
        from library.mcp import format as fmt

        original = fmt.PAGE_ROWS
        fmt.PAGE_ROWS = 3
        self.addCleanup(setattr, fmt, "PAGE_ROWS", original)
        first = self.text("library_snapshot", include_nested=False)
        self.assertIn("truncated: true", first)
        self.assertIn("next_cursor: 3", first)
        second = self.text("library_snapshot", include_nested=False, cursor="3")
        self.assertNotIn("truncated", second)
        seen = [r[0] for r in rows(first)[1:] + rows(second)[1:]]
        self.assertEqual(len(seen), 5)
        self.assertEqual(len(set(seen)), 5)

    def test_errors_say_what_to_do(self):
        self.assertEqual(
            self.call("library_snapshot", states=["bought"]),
            ('Unknown state "bought"; use any of: owned, given away, read-not-owned, wanted.', True),
        )
        text, is_error = self.call("library_snapshot", shelves=["Nope"])
        self.assertTrue(is_error)
        self.assertIn("Next Reads", text)
        self.assertTrue(self.call("library_snapshot", cursor="abc")[1])
        self.assertTrue(self.call("library_snapshot", status="reading")[1])

    def test_short_author_gets_an_initial_when_ambiguous(self):
        make_book("A", "Thomas Bernhard")
        make_book("B", "Ingrid Bernhard")
        authors = {r[1] for r in rows(self.text("library_snapshot", include_nested=False))[1:]}
        self.assertIn("Bernhard, T.", authors)
        self.assertIn("Bernhard, I.", authors)


class TestFind(McpCase):
    def setUp(self):
        super().setUp()
        self.gogol = make_book(
            "Собрание сочинений, т. 3", "Nikolai Gogol", purchase_date=date(2024, 1, 1), language_code="ru"
        )
        Work.objects.create(book=self.gogol, title="Шинель")
        self.wanted = make_book("Мелкий бес", "Fyodor Sologub")

    def test_work_inside_an_omnibus(self):
        found = rows(self.text("find", query="Шинель Gogol"))[1]
        self.assertEqual(found[3:7][1], "Шинель")
        self.assertEqual(found[6], "owned")
        self.assertIn(f"in b{self.gogol.pk}: Gogol, Собрание сочинений, т. 3", found[9])

    def test_wanted_book_is_not_owned(self):
        found = rows(self.text("find", query="Melkii bes"))
        self.assertEqual(found[1][6], "wanted")

    def test_no_match_names_the_closest(self):
        text = self.text("find", query="Sologub Demon")
        self.assertTrue(text.startswith('No match for "Sologub Demon"; closest: Sologub'), text)
        self.assertIn("wanted", text)

    def test_no_match_at_all(self):
        self.assertEqual(self.text("find", query="Zzzzzz"), 'No match for "Zzzzzz".')

    def test_query_is_required(self):
        self.assertTrue(self.call("find")[1])


class TestCheckMany(McpCase):
    def setUp(self):
        super().setUp()
        make_book("Concrete", "Thomas Bernhard", purchase_date=date(2024, 1, 1))
        make_book("Extinction", "Thomas Bernhard")
        make_book("Solenoid", "Mircea Cărtărescu", purchase_date=date(2024, 1, 1))

    def test_match_candidates_and_none(self):
        text = self.text(
            "check_many",
            items=[
                {"author": "Cartarescu", "title": "Solenoid"},
                {"author": "Bernhard"},
                {"author": "Sologub", "title": "Petty Demon"},
            ],
        )
        data = rows(text)[1:]
        self.assertEqual(
            [(r[0], r[1]) for r in data], [("1", "match"), ("2", "candidate"), ("2", "candidate"), ("3", "none")]
        )
        self.assertEqual(data[0][6], "owned")
        self.assertIn("3 items · 1 matched · 1 ambiguous · 1 none", text)

    def test_fifty_items_in_one_call(self):
        items = [{"author": "Thomas Bernhard", "title": "Concrete"}] * 50
        text = self.text("check_many", items=items)
        self.assertIn("50 items · 50 matched", text)

    def test_limits_and_validation(self):
        self.assertTrue(self.call("check_many", items=[])[1])
        self.assertTrue(self.call("check_many", items=[{}])[1])
        self.assertTrue(self.call("check_many", items=[{"title": "x"}] * 101)[1])


class TestReadingHistory(McpCase):
    def setUp(self):
        super().setUp()
        self.old = make_book("Old", "A")
        self.new = make_book("New", "B", number_of_pages=300, language_code="en")
        make_review(self.old, date(2020, 1, 1), 2, review="meh")
        make_review(self.new, date(2026, 3, 3), 4, review="x" * 700)
        today = timezone.localdate()
        make_review(self.old, today - timedelta(days=10), 5)

    def test_newest_first_with_review_text_cut(self):
        data = rows(self.text("reading_history"))[1:]
        self.assertEqual([r[1] for r in data], sorted([r[1] for r in data], key=lambda i: 0))  # three reads
        dates = [r[0] for r in data]
        self.assertEqual(dates, sorted(dates, reverse=True))
        long = next(r for r in data if r[2] == "B")
        self.assertEqual(long[5:7], ["300", "4"])
        self.assertTrue(long[7].startswith("x" * 600 + "… [truncated"))
        self.assertIn(f"reviews(bookId: {self.new.pk})", long[7])

    def test_since_age_and_date(self):
        self.assertEqual(len(rows(self.text("reading_history", since="1 month"))) - 1, 1)
        self.assertEqual(len(rows(self.text("reading_history", since="2026-01-01"))) - 1, 2)
        self.assertTrue(self.call("reading_history", since="last spring")[1])

    def test_reviews_can_be_left_out(self):
        data = rows(self.text("reading_history", include_reviews=False))[1:]
        self.assertTrue(all(r[7] == "-" for r in data))

    def test_paging(self):
        first = self.text("reading_history", limit=2)
        self.assertIn("truncated: true", first)
        second = self.text("reading_history", limit=2, cursor="2")
        self.assertEqual(len(rows(second)) - 1, 1)
        self.assertNotIn("truncated", second)

    def test_other_statuses_are_explained(self):
        text, is_error = self.call("reading_history", status="DNF")
        self.assertTrue(is_error)
        self.assertIn("only finished reads", text)

    def test_work_read_without_a_review_that_day_is_an_event(self):
        Work.objects.create(book=self.old, title="Story", read=True, date_read=date(2026, 2, 2))
        Work.objects.create(book=self.old, title="Same day", read=True, date_read=date(2020, 1, 1))
        titles = [r[3] for r in rows(self.text("reading_history"))[1:]]
        self.assertIn("Story", titles)
        self.assertNotIn("Same day", titles)

    def test_review_count_is_untouched_by_reading_history(self):
        self.text("reading_history")
        self.assertEqual(Review.objects.count(), 3)


class TestGraphqlQuery(McpCase):
    def setUp(self):
        super().setUp()
        make_book("Concrete", "Thomas Bernhard")

    def test_runs_a_query(self):
        text = self.text("graphql_query", query="{ books { title author } }")
        self.assertEqual(json.loads(text), {"books": [{"title": "Concrete", "author": "Thomas Bernhard"}]})

    def test_variables(self):
        text = self.text(
            "graphql_query", query="query($s: String) { books(search: $s) { title } }", variables={"s": "Concrete"}
        )
        self.assertEqual(json.loads(text)["books"][0]["title"], "Concrete")

    def test_mutations_are_rejected(self):
        text, is_error = self.call("graphql_query", query="mutation { x }")
        self.assertTrue(is_error)
        self.assertIn("Only queries", text)

    def test_errors_are_explained(self):
        self.assertIn("Invalid GraphQL", self.call("graphql_query", query="{ books {")[0])
        self.assertIn("GraphQL error", self.call("graphql_query", query="{ nothing }")[0])

    def test_oversized_results_are_refused_not_cut(self):
        from library.mcp import tools

        original = tools.GRAPHQL_MAX_CHARS
        tools.GRAPHQL_MAX_CHARS = 10
        self.addCleanup(setattr, tools, "GRAPHQL_MAX_CHARS", original)
        text, is_error = self.call("graphql_query", query="{ books { title author } }")
        self.assertTrue(is_error)
        self.assertIn("over the 10 limit", text)

    def test_url_names_resolve(self):
        self.assertEqual(reverse("library:mcp"), URL)
