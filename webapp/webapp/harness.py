"""Test harness shared by every app: a Playwright browser case and the query-budget case.

Browser tests are skipped unless ``BROWSER_TESTS=1``; run them with
``BROWSER_TESTS=1 DJANGO_DEVELOPMENT=1 uv run python manage.py test --parallel 4 library.test_browser planner.test_browser tasks.test_browser training.test_browser webapp.test_browser``.
Set ``BROWSER_HEADED=1`` to watch the browser (without ``--parallel``).

A browser test can also show a change: ``snap`` saves a screenshot and ``recording`` a video, into ``CAPTURE_DIR``
(``.claude-run/media`` in the repository by default). The Claude workflow puts them on its pull requests; it writes
those tests into ``webapp/capture/``, which git ignores, and runs them with ``manage.py test capture``.
"""

import json
import os
import tempfile
import threading
import unittest
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.db import connection
from django.http.response import HttpResponseBase
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django_tasks_db.management.commands.db_worker import Worker
from oauth2_provider.models import AccessToken, get_application_model
from playwright.sync_api import (
    Browser,
    ConsoleMessage,
    FloatRect,
    Locator,
    Page,
    Playwright,
    ViewportSize,
    expect,
    sync_playwright,
)

from library.models import ApiToken

AXE = Path(__file__).parent / "testing" / "axe.min.js"  # vendored, see scripts/vendor-js.sh

VIEWPORTS: dict[str, ViewportSize] = {
    "mobile": {"width": 375, "height": 800},
    "tablet": {"width": 768, "height": 900},
    "laptop": {"width": 1050, "height": 900},
    "desktop": {"width": 1440, "height": 900},
}

# How long an `expect` waits for what it expects (5 s by default): CI runs several browsers on a small machine, and a test
# that passes doesn't wait any longer for it.
expect.set_options(timeout=15_000)

# Playwright's sync API runs an event loop that Django treats as an async context.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")


def capture_dir() -> Path:
    """Where `snap` and `recording` save."""
    folder = os.environ.get("CAPTURE_DIR") or Path(__file__).resolve().parents[2] / ".claude-run" / "media"
    return Path(folder)


def browser_test[T](cls: type[T]) -> type[T] | Callable[..., Any]:
    return unittest.skipUnless(os.environ.get("BROWSER_TESTS") == "1", "set BROWSER_TESTS=1 to run browser tests")(cls)


def run_tasks() -> None:
    """Run every enqueued background task now, as the worker process would."""
    Worker(
        queue_names=["*"],
        excluded_queue_names=[],
        interval=0,
        batch=True,
        backend_name="default",
        startup_delay=False,
        max_tasks=None,
        worker_id="tests",
    ).run()


class BrowserTestCase(StaticLiveServerTestCase):
    """Live server on 127.0.0.1 plus a logged-in Playwright ``page`` per test."""

    host = "127.0.0.1"
    username = "browser"
    password = "browser-pass"
    browser_args: list[str] = []  # extra Chromium flags for an app's tests

    playwright: Playwright
    browser: Browser
    page: Page

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(
            headless=os.environ.get("BROWSER_HEADED") != "1", args=cls.browser_args
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.browser.close()
        cls.playwright.stop()
        super().tearDownClass()

    def setUp(self) -> None:
        # the household's owner: a superuser opens every app (`webapp.access`)
        self.user = get_user_model().objects.create_superuser(self.username, password=self.password)
        self.page = self.browser.new_page()
        self.js_errors: list[str] = []
        self.page.on("pageerror", lambda e: self.js_errors.append(str(e)))
        self.page.on("console", self._record_console_error)
        self.login()

    def tearDown(self) -> None:
        self.page.close()

    def __getstate__(self) -> dict[str, Any]:
        """What `--parallel` sends of a test between its processes: all of it before it runs, and then, when a `subTest`
        failed, which one it is. An open page can't be sent, and the results of every other test would be lost with it."""
        if "page" not in self.__dict__:
            return self.__dict__.copy()
        return {name: self.__dict__[name] for name in ("_testMethodName", "_testMethodDoc")}

    def boxes(self, *parts: Locator) -> list[FloatRect]:
        """Where these parts of the page are, all at one moment: between two calls of `bounding_box` the page may move,
        as a dialog does that is still loading something."""
        boxes: list[FloatRect] = self.page.evaluate(
            """parts => parts.map((part) => {
                const { x, y, width, height } = part.getBoundingClientRect();
                return { x, y, width, height };
            })""",
            [part.element_handle() for part in parts],
        )
        return boxes

    def wait_for_scripts(self) -> None:
        """Wait until the page's scripts have started. A click that leads to another page returns before then: see
        something of the new page first, then call this, then use what Alpine or htmx runs."""
        self.page.wait_for_load_state("load")
        self.page.wait_for_function("() => window.Alpine && !document.querySelector('[x-cloak]')")

    def _record_console_error(self, message: ConsoleMessage) -> None:
        if message.type == "error" and "Failed to load resource" not in message.text:
            self.js_errors.append(message.text)

    def assert_accessible(self) -> None:
        """axe-core finds nothing serious or critical on the page as it is now."""
        self.page.wait_for_load_state("networkidle")
        if not self.page.evaluate("'axe' in window"):
            self.page.add_script_tag(content=AXE.read_text())
        found = self.page.evaluate(
            """async () => (await axe.run(document, { resultTypes: ['violations'] })).violations
                .filter(v => v.impact === 'serious' || v.impact === 'critical')
                .map(v => `${v.id}: ${v.nodes.slice(0, 3).map(n => n.target.join(' ')).join(' | ')}`)"""
        )
        self.assertEqual(found, [])

    def assert_no_js_errors(self) -> None:
        self.assertEqual(self.js_errors, [])

    def run_tasks_in_background(self) -> None:
        """`run_tasks` in a thread with its own connection, while the page goes on."""

        def work() -> None:
            try:
                run_tasks()
            finally:
                connection.close()

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 20)

    def set_viewport(self, name: str) -> None:
        self.page.set_viewport_size(VIEWPORTS[name])

    def snap(self, name: str, page: Page | None = None) -> Path:
        """Save a screenshot of the whole page as `<name>.png` in the capture folder."""
        target = capture_dir() / f"{name}.png"
        (page or self.page).screenshot(path=target, full_page=True)
        return target

    @contextmanager
    def recording(self, name: str, viewport: str = "mobile") -> Iterator[Page]:
        """A second page, signed in like `page`, whose video is saved as `<name>.webm` when the block ends.
        Pause between steps (``page.wait_for_timeout(800)``) so the video can be followed."""
        size = VIEWPORTS[viewport]
        with tempfile.TemporaryDirectory() as raw:
            context = self.browser.new_context(
                storage_state=self.page.context.storage_state(),
                viewport=size,
                record_video_dir=raw,
                record_video_size=size,
            )
            page = context.new_page()
            page.on("pageerror", lambda e: self.js_errors.append(str(e)))
            page.on("console", self._record_console_error)
            try:
                yield page
                video = page.video
                assert video is not None
                context.close()  # ends the recording
                video.save_as(capture_dir() / f"{name}.webm")
            finally:
                context.close()

    def accept_dialogs(self) -> None:
        """Accept native confirm() dialogs (hx-confirm)."""
        self.page.on("dialog", lambda d: d.accept())

    def dismiss_dialogs(self) -> None:
        self.page.on("dialog", lambda d: d.dismiss())

    def url(self, path: str = "") -> str:
        return f"{self.live_server_url}{path}"

    def login(self) -> None:
        """Sign `user` in with a session cookie, without opening a page (`login_with_form` goes through the form)."""
        client = Client()
        client.force_login(self.user)
        name = settings.SESSION_COOKIE_NAME
        self.page.context.add_cookies([{"name": name, "value": client.cookies[name].value, "url": self.url()}])

    def login_with_form(self) -> None:
        self.page.goto(self.url("/accounts/login/"))
        self.page.fill("input[name=username]", self.username)
        self.page.fill("input[name=password]", self.password)
        self.page.click("[type=submit]")
        self.page.wait_for_load_state()


class QueryBudgetCase(TestCase):
    """A case whose pages must run in a constant number of queries however much data there is. Subclasses
    implement `grow()`, which adds one round of rows of every kind the page reads."""

    def grow(self, count: int) -> object:
        raise NotImplementedError

    def count(self, call: Callable[[], HttpResponseBase]) -> int:
        with CaptureQueriesContext(connection) as ctx:
            response = call()
        self.assertEqual(response.status_code, 200)
        return len(ctx)

    def assert_budget(self, call: Callable[[], HttpResponseBase], budget: int) -> None:
        """`call()` must run in at most `budget` queries, whatever the row count."""
        before = self.count(call)
        self.grow(6)
        after = self.count(call)
        self.assertEqual(before, after, "query count grows with the amount of data (N+1)")
        self.assertLessEqual(after, budget, f"{after} queries, budget {budget}")


MCP_URL = "/library/mcp"


def api_token(user: Any) -> str:
    """A read-only API token for `user` (what scripts call the MCP server with)."""
    _, key = ApiToken.issue(user)
    return key


class McpCase(TestCase):
    """Calls to the MCP server with an API token (every read scope), or with OAuth `scopes` when a test grants
    them (`grant`)."""

    def setUp(self) -> None:
        self.user = get_user_model().objects.create_superuser("reader", password="p")
        self.key = api_token(self.user)
        self.authorization = f"Token {self.key}"

    def grant(self, *scopes: str) -> None:
        """Call from now on as claude.ai would, with an OAuth token carrying these scopes."""
        application = get_application_model().objects.create(
            name="Claude",
            client_type="confidential",
            authorization_grant_type="authorization-code",
            redirect_uris="https://claude.ai/api/mcp/auth_callback",
        )
        AccessToken.objects.create(
            user=self.user,
            application=application,
            token="granted-token",
            expires=timezone.now() + timedelta(hours=1),
            scope=" ".join(scopes),
        )
        self.authorization = "Bearer granted-token"

    def rpc(self, method: str, params: dict[str, Any] | None = None, key: str | None = None, **extra: Any) -> Any:
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
        if params is not None:
            body["params"] = params
        return self.client.post(
            MCP_URL,
            json.dumps(body),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {key}" if key else self.authorization,
            **extra,
        )

    def call(self, name: str, /, **arguments: Any) -> tuple[str, bool]:
        """(text, is_error) of a tool call."""
        result = self.rpc("tools/call", {"name": name, "arguments": arguments}).json()["result"]
        return result["content"][0]["text"], result["isError"]

    def text(self, name: str, /, **arguments: Any) -> str:
        text, is_error = self.call(name, **arguments)
        self.assertFalse(is_error, text)
        return text
