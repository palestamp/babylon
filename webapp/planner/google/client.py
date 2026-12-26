"""The Google Calendar API, read through a service account: the calendar is shared with its address, so there is
no consent screen and nothing to renew by hand. `events.list` reads the invitations; `freeBusy.query` reads when a
calendar is busy, which is all that one shared as "See only free/busy" gives."""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import requests
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import service_account

from webapp import http_client

SCOPES = [
    "https://www.googleapis.com/auth/calendar.events.readonly",
    "https://www.googleapis.com/auth/calendar.freebusy",
]
API = "https://www.googleapis.com/calendar/v3"
PAGE_SIZE = 250
BUSY_RANGE = timedelta(days=31)  # asked for at once: Google refuses a free/busy query over too long a time
# what a calendar is shared with, in the words of Google Calendar
DETAILS = "See all event details"
FREE_BUSY = "See only free/busy (hide details)"


class GoogleError(Exception):
    """The sync can't go on; the message is shown on the planner's settings page."""


class SyncTokenExpired(GoogleError):
    """Google forgot where the last sync stopped (410): read everything again."""


@dataclass
class Listing:
    items: list[dict[str, Any]] = field(default_factory=list)
    sync_token: str = ""


def _google_message(response: requests.Response) -> str:
    try:
        return str(response.json()["error"]["message"])
    except ValueError, KeyError, TypeError:
        return response.reason or str(response.status_code)


def _moment(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


class Client:
    def __init__(self, key_file: str) -> None:
        try:
            self.credentials = service_account.Credentials.from_service_account_file(key_file, scopes=SCOPES)
        except (OSError, ValueError) as error:
            raise GoogleError(f"Can't read the service account key {key_file}: {error}") from error
        self._lock = threading.Lock()

    @property
    def email(self) -> str:
        return str(self.credentials.service_account_email)

    def _token(self) -> str:
        with self._lock:
            if not self.credentials.valid:
                try:
                    self.credentials.refresh(Request(session=http_client.session))
                except GoogleAuthError as error:
                    raise GoogleError(f"Google refused the service account key: {error}") from error
            return str(self.credentials.token)

    def events(
        self,
        calendar_id: str,
        *,
        sync_token: str = "",
        time_min: datetime | None = None,
        ical_uid: str = "",
    ) -> Listing:
        """Every page of `events.list`: what changed since `sync_token`, or everything ending after `time_min`, or
        the occurrences of one event (its iCalendar UID: the recurring event and its exceptions)."""
        params: dict[str, Any] = {"maxResults": PAGE_SIZE}
        if sync_token:
            params["syncToken"] = sync_token
        if time_min is not None:
            params["timeMin"] = time_min.astimezone(UTC).isoformat().replace("+00:00", "Z")
        if ical_uid:
            params["iCalUID"] = ical_uid
        listing = Listing()
        url = f"{API}/calendars/{quote(calendar_id, safe='')}/events"
        while True:
            page = self._get(url, dict(params), calendar_id)
            listing.items.extend(page.get("items", []))
            if "nextPageToken" not in page:
                listing.sync_token = page.get("nextSyncToken", "")
                return listing
            params["pageToken"] = page["nextPageToken"]

    def busy(self, calendar_id: str, begin: datetime, end: datetime, zone: str) -> list[tuple[datetime, datetime]]:
        """When a calendar is busy between two times (UTC, cut off at both), whole or not at all: a part of it that can't
        be read raises. The days of its all-day events are asked for in the time zone `zone`."""
        found: list[tuple[datetime, datetime]] = []
        cursor, end = begin.astimezone(UTC), end.astimezone(UTC)
        while cursor < end:
            until = min(cursor + BUSY_RANGE, end)
            found += self._busy(calendar_id, cursor, until, zone)
            cursor = until
        return found

    def _busy(self, calendar_id: str, begin: datetime, end: datetime, zone: str) -> list[tuple[datetime, datetime]]:
        body = {
            "timeMin": begin.isoformat(),
            "timeMax": end.isoformat(),
            "timeZone": zone,
            "items": [{"id": calendar_id}],
        }
        response = self._answer(
            lambda headers: http_client.post_json(f"{API}/freeBusy", json=body, headers=headers), calendar_id, FREE_BUSY
        )
        try:
            calendars = {name.lower(): found for name, found in response.json()["calendars"].items()}
            calendar = calendars[calendar_id.lower()]
            errors = [str(error["reason"]) for error in calendar.get("errors", [])]
            times = [] if errors else [(_moment(each["start"]), _moment(each["end"])) for each in calendar["busy"]]
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise GoogleError(f"Google didn't say when the calendar {calendar_id} is busy.") from error
        if "notFound" in errors:  # said of the calendar, in an answer that is otherwise fine
            raise self._not_shared(calendar_id, FREE_BUSY)
        if errors:
            raise GoogleError(f"Google can't say when the calendar {calendar_id} is busy: {', '.join(errors)}.")
        return times

    def _not_shared(self, calendar_id: str, access: str) -> GoogleError:
        return GoogleError(
            f'The calendar {calendar_id} isn\'t shared with {self.email}: share it there with "{access}".'
        )

    def _get(self, url: str, params: dict[str, Any], calendar_id: str) -> dict[str, Any]:
        response = self._answer(
            lambda headers: http_client.get(url, params=params, headers=headers), calendar_id, DETAILS
        )
        result: dict[str, Any] = response.json()
        return result

    def _answer(
        self, send: Callable[[dict[str, str]], requests.Response], calendar_id: str, access: str
    ) -> requests.Response:
        """Google's answer to a request about a calendar, which has to be shared with `access` for it."""
        try:
            return send({"Authorization": f"Bearer {self._token()}"})
        except requests.HTTPError as error:
            status = error.response.status_code if error.response is not None else 0
            message = _google_message(error.response) if error.response is not None else str(error)
            if status == 410:
                raise SyncTokenExpired(message) from error
            if status == 404:
                raise self._not_shared(calendar_id, access) from error
            raise GoogleError(f"Google Calendar answered {status}: {message}") from error
        except requests.RequestException as error:
            raise GoogleError(f"Google Calendar can't be reached: {error}") from error


_clients: dict[str, Client] = {}


def client(key_file: str) -> Client:
    """One client per key file and process, so its access token is reused until it expires."""
    if key_file not in _clients:
        _clients[key_file] = Client(key_file)
    return _clients[key_file]
