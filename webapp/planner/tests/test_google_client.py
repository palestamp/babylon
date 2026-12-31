"""The Google Calendar API client (`planner/google/client.py`) with HTTP and the service account key patched,
and the `sync_google_calendar` command."""

import json
from datetime import UTC, datetime
from io import StringIO
from typing import Any
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import requests
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings
from google.auth.exceptions import RefreshError

from planner.google import client as google
from planner.google.client import Client, GoogleError, SyncTokenExpired
from planner.services.google_sync import SyncResult
from planner.services.work_sync import WorkResult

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


WORK = "Me@work.example.com"


def meeting(**fields: Any) -> dict[str, Any]:
    """An event as Google lists it for a calendar shared as free/busy only."""
    return {
        "id": "abc",
        "iCalUID": "abc@google.com",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-07T10:00:00+01:00", "timeZone": "Europe/Amsterdam"},
        "end": {"dateTime": "2026-12-07T11:30:00+01:00", "timeZone": "Europe/Amsterdam"},
        "htmlLink": "https://www.google.com/calendar/event?eid=abc",
        **fields,
    }


class MeetingsTests(ClientCase):
    BEGIN, END = datetime(2026, 12, 6, 23, tzinfo=UTC), datetime(2026, 12, 13, 23, tzinfo=UTC)

    def read(self) -> list[google.Meeting]:
        return self.api.meetings(WORK, self.BEGIN, self.END, ZoneInfo("Europe/Amsterdam"))

    def test_the_scope_is_no_more_than_reading_events(self) -> None:
        self.assertEqual([scope.rsplit("/", 1)[1] for scope in google.SCOPES], ["calendar.events.readonly"])

    def test_every_event_comes_back_with_its_ids_and_times(self) -> None:
        pages = (
            answer(200, {"items": [meeting()], "nextPageToken": "p2"}),
            answer(200, {"items": [meeting(id="b", iCalUID="b@google.com")]}),
        )
        with self.get(*pages) as get:
            first, second = self.read()

        start, end = datetime(2026, 12, 7, 9, tzinfo=UTC), datetime(2026, 12, 7, 10, 30, tzinfo=UTC)
        self.assertEqual(
            first,
            google.Meeting("abc", "abc@google.com", start, end, "https://www.google.com/calendar/event?eid=abc"),
        )
        self.assertEqual(second.id, "b")
        asked = get.call_args_list[0].kwargs["params"]
        self.assertEqual(
            (asked["singleEvents"], asked["timeMin"], asked["timeMax"]),
            ("true", "2026-12-06T23:00:00Z", "2026-12-13T23:00:00Z"),
        )
        self.assertNotIn("summary", asked["fields"])
        self.assertEqual(get.call_args_list[1].kwargs["params"]["pageToken"], "p2")

    def test_a_whole_day_is_one_by_the_clock_here(self) -> None:
        day = meeting(start={"date": "2026-12-08"}, end={"date": "2026-12-10"})
        with self.get(answer(200, {"items": [day]})):
            (found,) = self.read()

        self.assertEqual(
            (found.start, found.end), (datetime(2026, 12, 7, 23, tzinfo=UTC), datetime(2026, 12, 9, 23, tzinfo=UTC))
        )

    def test_what_takes_no_time_is_left_out(self) -> None:
        items = [
            meeting(status="cancelled"),
            meeting(transparency="transparent"),
            meeting(attendees=[{"self": True, "responseStatus": "declined"}]),
            meeting(end=meeting()["start"]),
        ]
        with self.get(answer(200, {"items": items})):
            self.assertEqual(self.read(), [])

    def test_a_calendar_that_is_not_shared(self) -> None:
        with (
            self.get(failing(404, {"error": {"message": "Not Found"}})),
            self.assertRaisesMessage(GoogleError, f"isn't shared with {SERVICE_ACCOUNT}") as raised,
        ):
            self.read()
        self.assertIn("See only free/busy (hide details)", str(raised.exception))

    def test_one_page_or_event_that_fails_fails_the_read(self) -> None:
        good = answer(200, {"items": [meeting()], "nextPageToken": "p2"})
        without_end = {name: value for name, value in meeting().items() if name != "end"}
        cases: list[tuple[str, requests.Response | Exception, str]] = [
            ("an event without an end", answer(200, {"items": [without_end]}), "didn't say when"),
            ("a time that is none", answer(200, {"items": [meeting(start={"dateTime": "x"})]}), "didn't say when"),
            ("a permission", failing(403, {"error": {"message": "Insufficient scopes"}}), "403: Insufficient scopes"),
            ("no connection", requests.ConnectionError("offline"), "can't be reached: offline"),
        ]
        for name, bad, message in cases:
            with self.subTest(name), self.get(good, bad), self.assertRaisesMessage(GoogleError, message):
                self.read()


class CommandTests(TestCase):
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
    def test_both_calendars_are_read_and_both_are_reported_when_one_fails(self) -> None:
        with (
            override_settings(GOOGLE_WORK_CALENDAR_ID=WORK),
            patch("planner.services.google_sync.sync", return_value=SyncResult(error="Google is down.")),
            patch("planner.services.work_sync.sync", return_value=WorkResult(ahead=3)),
            self.assertRaisesMessage(CommandError, "Google is down.\nWork calendar: 3 meetings ahead"),
        ):
            self.run_command()

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_CALENDAR_ID="me@example.com")
    def test_a_failure_fails_the_command(self) -> None:
        with (
            patch("planner.services.google_sync.sync", return_value=SyncResult(error="Google is down.")),
            self.assertRaisesMessage(CommandError, "Google is down."),
        ):
            self.run_command()
