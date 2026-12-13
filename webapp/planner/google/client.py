"""The Google Calendar API, read through a service account: the calendar is shared with its address, so there is
no consent screen and nothing to renew by hand. Only `events.list` is used."""

import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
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

    def _get(self, url: str, params: dict[str, Any], calendar_id: str) -> dict[str, Any]:
        try:
            response = http_client.get(url, params=params, headers={"Authorization": f"Bearer {self._token()}"})
        except requests.HTTPError as error:
            status = error.response.status_code if error.response is not None else 0
            message = _google_message(error.response) if error.response is not None else str(error)
            if status == 410:
                raise SyncTokenExpired(message) from error
            if status == 404:
                raise GoogleError(
                    f"The calendar {calendar_id} isn't shared with {self.email}: share it there with "
                    '"See all event details".'
                ) from error
            raise GoogleError(f"Google Calendar answered {status}: {message}") from error
        except requests.RequestException as error:
            raise GoogleError(f"Google Calendar can't be reached: {error}") from error
        result: dict[str, Any] = response.json()
        return result


_clients: dict[str, Client] = {}


def client(key_file: str) -> Client:
    """One client per key file and process, so its access token is reused until it expires."""
    if key_file not in _clients:
        _clients[key_file] = Client(key_file)
    return _clients[key_file]
