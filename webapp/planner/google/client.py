"""The Google Calendar API, read through a service account: the calendar is shared with its address, so there is
no consent screen and nothing to renew by hand. `events.list` reads the invitations, and the times of a calendar that is
only shared as "See only free/busy": its events then have an id, a time and a link, but no title."""

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, tzinfo
from typing import Any
from urllib.parse import quote

import requests
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2 import service_account

from webapp import http_client

SCOPES = ["https://www.googleapis.com/auth/calendar.events.readonly"]
API = "https://www.googleapis.com/calendar/v3"
PAGE_SIZE = 250
MEETINGS_PAGE_SIZE = 2500  # the most Google gives at once: a year of meetings in a page or two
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


@dataclass(frozen=True)
class Meeting:
    """An event that keeps a calendar busy. `id` is its own (an occurrence's too), `uid` the one a whole series shares."""

    id: str
    uid: str
    start: datetime
    end: datetime
    link: str = ""
    changed: datetime | None = None


def _google_message(response: requests.Response) -> str:
    try:
        return str(response.json()["error"]["message"])
    except ValueError, KeyError, TypeError:
        return response.reason or str(response.status_code)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _moment(given: dict[str, str], tz: tzinfo) -> datetime:
    """A start or an end: a time, or a whole day in `tz`."""
    if "dateTime" in given:
        return datetime.fromisoformat(given["dateTime"]).astimezone(UTC)
    return datetime.combine(date.fromisoformat(given["date"]), time.min, tz).astimezone(UTC)


def _is_busy(item: dict[str, Any]) -> bool:
    """(The last two are only known of a calendar shared with more than free/busy.)"""
    declined = any(a.get("self") and a.get("responseStatus") == "declined" for a in item.get("attendees", ()))
    return item.get("status") != "cancelled" and item.get("transparency") != "transparent" and not declined


def _meeting(item: dict[str, Any], tz: tzinfo) -> Meeting:
    start, end = _moment(item["start"], tz), _moment(item["end"], tz)
    changed = datetime.fromisoformat(item["updated"]) if "updated" in item else None
    return Meeting(item["id"], item["iCalUID"], start, end, item.get("htmlLink", ""), changed)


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
            params["timeMin"] = _stamp(time_min)
        if ical_uid:
            params["iCalUID"] = ical_uid
        return self._pages(calendar_id, params, DETAILS)

    def meetings(self, calendar_id: str, begin: datetime, end: datetime, tz: tzinfo) -> list[Meeting]:
        """The events that keep a calendar busy between two times, recurring ones one by one, whole or not at all: anything
        that can't be read raises. All-day events are days in `tz`. Of a calendar shared as `FREE_BUSY` Google lists only
        what counts as busy, without titles."""
        params = {
            "maxResults": MEETINGS_PAGE_SIZE,
            "singleEvents": "true",
            "timeMin": _stamp(begin),
            "timeMax": _stamp(end),
            "fields": "nextPageToken,items(id,iCalUID,status,updated,transparency,start,end,htmlLink,"
            "attendees(self,responseStatus))",
        }
        items = self._pages(calendar_id, params, FREE_BUSY).items
        try:
            found = [_meeting(item, tz) for item in items if _is_busy(item)]
        except (KeyError, TypeError, ValueError) as error:
            raise GoogleError(f"Google didn't say when the calendar {calendar_id} is busy.") from error
        return [meeting for meeting in found if meeting.end > meeting.start]

    def _pages(self, calendar_id: str, params: dict[str, Any], access: str) -> Listing:
        listing, params = Listing(), dict(params)
        url = f"{API}/calendars/{quote(calendar_id, safe='')}/events"
        while True:
            page = self._get(url, dict(params), calendar_id, access)
            listing.items.extend(page.get("items", []))
            if "nextPageToken" not in page:
                listing.sync_token = page.get("nextSyncToken", "")
                return listing
            params["pageToken"] = page["nextPageToken"]

    def _not_shared(self, calendar_id: str, access: str) -> GoogleError:
        return GoogleError(
            f'The calendar {calendar_id} isn\'t shared with {self.email}: share it there with "{access}".'
        )

    def _get(self, url: str, params: dict[str, Any], calendar_id: str, access: str) -> dict[str, Any]:
        response = self._answer(
            lambda headers: http_client.get(url, params=params, headers=headers), calendar_id, access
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
