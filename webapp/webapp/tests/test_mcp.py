"""The MCP server shared by the apps: JSON-RPC, credentials and the OAuth sign-in (each app tests its tools)."""

import base64
import hashlib
import json
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from oauth2_provider.models import AccessToken, get_application_model

from webapp.harness import MCP_URL as URL
from webapp.harness import McpCase
from webapp.mcp_server.registry import toolsets


class TestRegistry(McpCase):
    def test_each_app_brings_its_tools_and_instructions(self) -> None:
        self.assertEqual([toolset.app for toolset in toolsets()], ["library", "planner", "training"])
        instructions = self.rpc("initialize", {}).json()["result"]["instructions"]
        self.assertIn("Library:", instructions)
        self.assertIn("Planner:", instructions)
        self.assertIn("Training:", instructions)

    def test_url_name(self) -> None:
        self.assertEqual(reverse("mcp"), URL)


class TestProtocol(McpCase):
    def test_initialize_negotiates_a_supported_version(self) -> None:
        result = self.rpc("initialize", {"protocolVersion": "2025-06-18"}).json()["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertEqual(result["serverInfo"]["name"], "babylon")
        self.assertIn("tools", result["capabilities"])

    def test_unknown_version_gets_the_latest_supported(self) -> None:
        result = self.rpc("initialize", {"protocolVersion": "1999-01-01"}).json()["result"]
        self.assertEqual(result["protocolVersion"], "2025-11-25")

    def test_notification_gets_an_empty_202(self) -> None:
        response = self.client.post(
            URL,
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {self.key}",
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.content, b"")

    def test_ping(self) -> None:
        self.assertEqual(self.rpc("ping").json()["result"], {})

    def test_tools_list_has_read_only_annotations(self) -> None:
        tools = {t["name"]: t for t in self.rpc("tools/list").json()["result"]["tools"]}
        self.assertLessEqual({"library_snapshot", "find", "check_many", "reading_history", "graphql_query"}, set(tools))
        self.assertIn("planner_plan", tools)  # every app's tools, from one server
        for tool in tools.values():
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["annotations"]["destructiveHint"])
            self.assertEqual(tool["inputSchema"]["type"], "object")

    def test_unknown_method_and_tool(self) -> None:
        self.assertEqual(self.rpc("resources/list").json()["error"]["code"], -32601)
        self.assertEqual(self.rpc("tools/call", {"name": "nope"}).json()["error"]["code"], -32602)

    def test_bad_json(self) -> None:
        response = self.client.post(URL, "{", content_type="application/json", HTTP_AUTHORIZATION=f"Token {self.key}")
        self.assertEqual(response.json()["error"]["code"], -32700)

    def test_batch(self) -> None:
        batch = [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        ]
        response = self.client.post(
            URL, json.dumps(batch), content_type="application/json", HTTP_AUTHORIZATION=f"Token {self.key}"
        )
        self.assertEqual([r["id"] for r in response.json()], [1, 2])

    def test_get_is_not_allowed(self) -> None:
        self.assertEqual(self.client.get(URL, HTTP_AUTHORIZATION=f"Token {self.key}").status_code, 405)


class TestAuth(McpCase):
    def test_no_credentials_points_to_the_oauth_metadata(self) -> None:
        response = self.client.post(URL, "{}", content_type="application/json")
        self.assertEqual(response.status_code, 401)
        self.assertIn("/.well-known/oauth-protected-resource/library/mcp", response["WWW-Authenticate"])

    def test_wrong_token(self) -> None:
        self.assertEqual(self.rpc("ping", key="nope").status_code, 401)

    def test_session_login_is_not_enough(self) -> None:
        self.client.login(username="reader", password="p")
        response = self.client.post(
            URL, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}), content_type="application/json"
        )
        self.assertEqual(response.status_code, 401)

    def bearer(self, scope: str) -> dict[str, Any]:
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

    def post(self, headers: dict[str, Any], body: dict[str, Any]) -> Any:
        return self.client.post(URL, json.dumps(body), content_type="application/json", **headers)

    def test_oauth_bearer_with_read_scope(self) -> None:
        headers = self.bearer("library:read")
        call = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "find", "arguments": {"query": "x"}},
        }
        self.assertFalse(self.post(headers, call).json()["result"]["isError"])

    def test_oauth_bearer_without_scopes_cannot_call_tools(self) -> None:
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

    def test_expired_bearer(self) -> None:
        headers = self.bearer("library:read")
        AccessToken.objects.update(expires=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.post(headers, {"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code, 401)

    def test_inactive_user(self) -> None:
        headers = self.bearer("library:read")
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.post(headers, {"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code, 401)


class TestOAuthSetup(TestCase):
    def test_metadata_documents(self) -> None:
        resource = self.client.get("/.well-known/oauth-protected-resource/library/mcp").json()
        self.assertTrue(resource["resource"].endswith("/library/mcp"))
        server = self.client.get("/.well-known/oauth-authorization-server").json()
        self.assertTrue(server["authorization_endpoint"].endswith("/o/authorize/"))
        self.assertTrue(server["token_endpoint"].endswith("/o/token/"))
        self.assertEqual(server["code_challenge_methods_supported"], ["S256"])
        self.assertEqual(
            set(server["scopes_supported"]),
            {"library:read", "library:write", "planner:read", "planner:write", "training:read", "training:write"},
        )

    def test_authorize_needs_the_babylon_login(self) -> None:
        response = self.client.get("/o/authorize/?client_id=x&response_type=code")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])

    def test_oauth_application_pages_are_not_exposed(self) -> None:
        get_user_model().objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        self.assertEqual(self.client.get("/o/applications/").status_code, 404)

    def test_create_mcp_client_command(self) -> None:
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

    def setUp(self) -> None:
        self.user = get_user_model().objects.create_superuser("reader", password="p")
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

    def authorize_params(self, **extra: str) -> dict[str, str]:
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

    def token(self, code: str, **extra: str) -> Any:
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

    def authorization_code(self) -> str:
        self.client.login(username="reader", password="p")
        self.assertEqual(self.client.get("/o/authorize/", self.authorize_params()).status_code, 200)
        response = self.client.post("/o/authorize/", {**self.authorize_params(), "allow": "Authorize"})
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlparse(response["Location"]).query)
        self.assertEqual(query["state"], ["abc"])
        self.client.logout()  # the token exchange comes from claude.ai's servers, not the browser
        return query["code"][0]

    def test_full_flow(self) -> None:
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

    def test_refresh_token_gives_a_new_access_token(self) -> None:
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

    def test_wrong_code_verifier_is_refused(self) -> None:
        self.assertEqual(self.token(self.authorization_code(), code_verifier="w" * 64).status_code, 400)

    def test_authorization_without_pkce_is_refused(self) -> None:
        self.client.login(username="reader", password="p")
        params = self.authorize_params()
        del params["code_challenge"], params["code_challenge_method"]
        response = self.client.get("/o/authorize/", params)
        self.assertNotEqual(response.status_code, 200)

    def test_plain_pkce_is_refused(self) -> None:
        self.client.login(username="reader", password="p")
        params = self.authorize_params(code_challenge_method="plain", code_challenge=self.verifier)
        response = self.client.post("/o/authorize/", {**params, "allow": "Authorize"})
        self.assertNotIn("code=", response.get("Location", ""))

    def test_other_redirect_uri_is_refused(self) -> None:
        self.client.login(username="reader", password="p")
        response = self.client.get("/o/authorize/", self.authorize_params(redirect_uri="https://evil.example/cb"))
        self.assertNotEqual(response.status_code, 200)
