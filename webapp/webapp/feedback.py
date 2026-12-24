"""The feedback box: a message typed in the corner of an app's page (`APPS`) becomes a GitHub issue.

The issue goes to `FEEDBACK_GITHUB_REPO` and carries the label `app:<app>` (`app:library`,
`app:planner`, `app:training`, `app:lexicon`, `app:herodotus`), taken from the page the message was sent from. Without `GITHUB_FEEDBACK_TOKEN` the box is not shown and the view is a 404.
"""

import logging
import re
import time
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import Resolver404, resolve
from django.views.decorators.http import require_POST

from webapp import http_client

logger = logging.getLogger(__name__)

APPS = (
    "library",
    "planner",
    "training",
    "lexicon",
    "herodotus",
)  # the apps that have the box; each is also the suffix of its label
MAX_MESSAGE = 2000
TITLE_LENGTH = 80
SECONDS_BETWEEN = 5  # one message per session in this time: a double click must not file two issues
SESSION_KEY = "feedback_sent_at"
GITHUB_API_VERSION = "2022-11-28"


class FeedbackUnavailable(Exception):
    """The issue could not be filed (no token, GitHub unreachable, or GitHub refused it)."""


def enabled() -> bool:
    return bool(settings.FEEDBACK_GITHUB_TOKEN)


def app_of(path: str) -> str | None:
    """The app a local page path belongs to (one of `APPS`); None for anything else."""
    if not path.startswith("/") or path.startswith("//"):
        return None  # not a path on this site (a protocol-relative URL would have a host)
    try:
        match = resolve(urlsplit(path).path)
    except Resolver404:
        return None
    return match.namespace if match.namespace in APPS else None


def issue_title(message: str) -> str:
    """The first line of the message, cut to `TITLE_LENGTH` characters."""
    first = next((line for line in message.splitlines() if line.strip()), "")
    title = " ".join(first.split())
    return title if len(title) <= TITLE_LENGTH else title[: TITLE_LENGTH - 1].rstrip() + "…"


def create_issue(app: str, message: str, page: str) -> tuple[int, str]:
    """File the issue; returns its number and URL. Raises `FeedbackUnavailable`."""
    if not enabled():
        raise FeedbackUnavailable("feedback is not configured")
    where = re.sub(r"[`\s]+", " ", page)[:200]  # one short line that cannot break out of its code span
    payload = {
        "title": issue_title(message),
        "body": f"{message}\n\n---\nSent from `{where}` ({app} app)",
        "labels": [f"app:{app}"],
    }
    headers = {
        "Authorization": f"Bearer {settings.FEEDBACK_GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
        "User-Agent": "babylon-feedback",
    }
    try:
        response = http_client.post_json(
            f"https://api.github.com/repos/{settings.FEEDBACK_GITHUB_REPO}/issues", json=payload, headers=headers
        )
        created = response.json()
        return int(created["number"]), str(created["html_url"])
    except (requests.RequestException, ValueError, KeyError, TypeError) as error:
        logger.warning("feedback: could not file the issue: %s", error)
        raise FeedbackUnavailable("GitHub did not accept the message") from error


@require_POST
def feedback(request: HttpRequest) -> HttpResponse:
    if not enabled():
        raise Http404("feedback is not configured")
    page = request.POST.get("page", "")
    app = app_of(page)
    message = request.POST.get("message", "").strip()
    if app is None or not message or len(message) > MAX_MESSAGE:
        return HttpResponseBadRequest(
            "a message of 1 to 2000 characters from a library, planner, training, Lexicon or Herodotus page is needed"
        )

    now = time.time()
    if now - float(request.session.get(SESSION_KEY, 0)) < SECONDS_BETWEEN:
        return render(request, "feedback/result.html", {"error": "One message at a time: wait a few seconds."})
    request.session[SESSION_KEY] = now  # set before the call, so a failed attempt is throttled too

    try:
        number, url = create_issue(app, message, page)
    except FeedbackUnavailable as error:
        return render(request, "feedback/result.html", {"error": f"Not sent: {error}. Your text is still here."})
    return render(request, "feedback/result.html", {"number": number, "url": url})
