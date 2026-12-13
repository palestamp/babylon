"""The Google Calendar API client (`planner/google/client.py`) with HTTP and the service account key patched,
and the `sync_google_calendar` command."""

import json
from datetime import UTC, datetime
from io import StringIO
from typing import Any
from unittest.mock import MagicMock, patch

import requests
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings
from google.auth.exceptions import RefreshError

from planner.google import client as google
from planner.google.client import Client, GoogleError, SyncTokenExpired
from planner.services.google_sync import SyncResult

SERVICE_ACCOUNT = "babylon@project.iam.gserviceaccount.com"


def answer(status: int, body: dict[str, Any]) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(body).encode()
    response.reason = "Reason"
    return response


def failing(status: int, body: dict[str, Any]) -> requests.HTTPError:
    return requests.HTTPError(response=answer(status, body))


class ClientCase(SimpleTestCase):
    def setUp(self) -> None:
        self.credentials = MagicMock(valid=False, token="access", service_account_email=SERVICE_ACCOUNT)
        self.credentials.refresh.side_effect = lambda request: setattr(self.credentials, "valid", True)
        patcher = patch.object(
            google.service_account.Credentials, "from_service_account_file", return_value=self.credentials
        )
        self.from_file = patcher.start()
        self.addCleanup(patcher.stop)
        self.api = Client("/keys/google.json")

    def get(self, *responses: requests.Response | Exception) -> Any:
        return patch.object(google.http_client, "get", side_effect=list(responses))


class ClientTests(ClientCase):
    def test_the_key_is_read_with_the_read_only_events_scope(self) -> None:
        self.from_file.assert_called_once_with("/keys/google.json", scopes=google.SCOPES)
        self.assertEqual(self.api.email, SERVICE_ACCOUNT)

    def test_a_key_that_cannot_be_read(self) -> None:
        with (
            patch.object(
                google.service_account.Credentials, "from_service_account_file", side_effect=FileNotFoundError("gone")
            ),
            self.assertRaisesMessage(GoogleError, "Can't read the service account key /keys/missing.json"),
        ):
            Client("/keys/missing.json")

    def test_every_page_is_read_and_the_last_one_gives_the_sync_token(self) -> None:
        pages = (
            answer(200, {"items": [{"id": "a"}], "nextPageToken": "p2"}),
            answer(200, {"items": [{"id": "b"}], "nextSyncToken": "s1"}),
        )
        with self.get(*pages) as get:
            listing = self.api.events("me@example.com", time_min=datetime(2026, 12, 6, 7, tzinfo=UTC))

        self.assertEqual(([item["id"] for item in listing.items], listing.sync_token), (["a", "b"], "s1"))
        first, second = get.call_args_list
        self.assertEqual(first.args[0], f"{google.API}/calendars/me%40example.com/events")
        self.assertEqual(first.kwargs["params"], {"maxResults": google.PAGE_SIZE, "timeMin": "2026-12-06T07:00:00Z"})
        self.assertEqual(second.kwargs["params"]["pageToken"], "p2")
        self.assertEqual(first.kwargs["headers"], {"Authorization": "Bearer access"})
        self.credentials.refresh.assert_called_once()

    def test_an_incremental_list_and_one_event(self) -> None:
        with self.get(answer(200, {"items": []}), answer(200, {"items": []})) as get:
            self.api.events("me@example.com", sync_token="s1")
            self.api.events("me@example.com", ical_uid="uid@google.com")

        self.assertEqual(get.call_args_list[0].kwargs["params"]["syncToken"], "s1")
        self.assertEqual(get.call_args_list[1].kwargs["params"]["iCalUID"], "uid@google.com")

    def test_a_forgotten_sync_token(self) -> None:
        with (
            self.get(failing(410, {"error": {"message": "Sync token is no longer valid"}})),
            self.assertRaises(SyncTokenExpired),
        ):
            self.api.events("me@example.com", sync_token="old")

    def test_a_calendar_not_shared_with_the_service_account(self) -> None:
        with (
            self.get(failing(404, {"error": {"message": "Not Found"}})),
            self.assertRaisesMessage(GoogleError, f"isn't shared with {SERVICE_ACCOUNT}"),
        ):
            self.api.events("me@example.com")

    def test_other_errors_carry_googles_message(self) -> None:
        cases: list[tuple[Exception, str]] = [
            (failing(403, {"error": {"message": "Calendar API has not been used"}}), "403: Calendar API has not"),
            (failing(500, {}), "500: Reason"),
            (requests.ConnectionError("offline"), "can't be reached: offline"),
        ]
        for error, message in cases:
            with self.subTest(message), self.get(error), self.assertRaisesMessage(GoogleError, message):
                self.api.events("me@example.com")

    def test_a_refused_key(self) -> None:
        self.credentials.refresh.side_effect = RefreshError("invalid_grant")

        with self.assertRaisesMessage(GoogleError, "Google refused the service account key"):
            self.api.events("me@example.com")

    def test_one_client_per_key_file(self) -> None:
        google._clients.clear()
        self.addCleanup(google._clients.clear)

        self.assertIs(google.client("/keys/google.json"), google.client("/keys/google.json"))


class CommandTests(SimpleTestCase):
    def run_command(self) -> str:
        out = StringIO()
        call_command("sync_google_calendar", stdout=out)
        return out.getvalue()

    def test_off_without_settings(self) -> None:
        with patch("planner.services.google_sync.sync") as sync:
            self.assertIn("not configured", self.run_command())
        sync.assert_not_called()

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_CALENDAR_ID="me@example.com")
    def test_it_reports_the_sync(self) -> None:
        with patch("planner.services.google_sync.sync", return_value=SyncResult(updated=1)):
            self.assertIn("0 new, 1 changed, 0 removed", self.run_command())

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_CALENDAR_ID="me@example.com")
    def test_a_failure_fails_the_command(self) -> None:
        with (
            patch("planner.services.google_sync.sync", return_value=SyncResult(error="Google is down.")),
            self.assertRaisesMessage(CommandError, "Google is down."),
        ):
            self.run_command()
