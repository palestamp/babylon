"""The timeline page (the bundle built from `clients/herodotus`: run `npm run build` there first). `TestTimeline` uses the
real API; `TestTimelineWithFakeApi` answers the page's calls itself, to fail, delay or count them."""

import re
import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import Locator, Route, expect

from herodotus.models import Canvas, CanvasSavedSearch, Event, EventCanvasOption, SavedSearch
from webapp.harness import BrowserTestCase, browser_test

Reply = dict[str, Any]


def day(offset: int) -> str:
    """A time near now, in the format of the API."""
    return (timezone.now() + timedelta(days=offset)).strftime("%Y-%m-%dT%H:%M")


_request = threading.Lock()


def one_at_a_time(get_response: Callable[[HttpRequest], HttpResponse]) -> Callable[[HttpRequest], HttpResponse]:
    """Middleware for these tests only. The page sends several requests at once, and the threads of Django's live
    server share one connection to the in-memory test database, where simultaneous queries mix up their rows."""

    def handle(request: HttpRequest) -> HttpResponse:
        with _request:
            return get_response(request)

    return handle


@override_settings(MIDDLEWARE=[f"{__name__}.one_at_a_time", *settings.MIDDLEWARE])
class TimelineCase(BrowserTestCase):
    def open_page(self) -> None:
        self.page.goto(self.url(reverse("herodotus:timeline")))
        self.canvases.first.wait_for()

    @property
    def canvases(self) -> Locator:
        return self.page.locator(".canvas-list-section .list-item")

    @property
    def dialog(self) -> Locator:
        return self.page.locator(".timeline-modal")

    def toast(self, text: str) -> Locator:
        return self.page.locator(".timeline-toast", has_text=text)

    def close_sidebar(self) -> None:
        self.page.click(".sidebar-close-button")  # it covers the right side of the timeline


@browser_test
class TestTimeline(TimelineCase):
    def test_events_are_added_edited_and_deleted(self) -> None:
        canvas = Canvas.objects.create(name="Antiquity")
        search = SavedSearch.objects.create(name="Punic", query='title:"punic"')
        CanvasSavedSearch.objects.create(canvas=canvas, saved_search=search, order=1)
        self.open_page()
        self.close_sidebar()
        self.page.get_by_role("button", name="Add Event").click()
        expect(self.dialog.locator("h3")).to_have_text("Add New Event")
        expect(self.page.get_by_label("Title:")).to_be_focused()
        self.page.get_by_label("Title:").fill('Punic Wars & "Hannibal"')
        self.page.get_by_label("Description:").fill("Rome and Carthage")
        self.dialog.get_by_role("button", name="Add Event").click()
        expect(self.dialog).to_have_count(0)
        expect(self.toast("Event created successfully!")).to_have_count(1)
        event = Event.objects.get()
        self.assertEqual((event.title, event.event_type), ('Punic Wars & "Hannibal"', "continuous"))

        shown = self.page.locator(".timeline-event-type-continuous", has_text="Punic Wars")
        shown.click()
        self.dialog.get_by_role("button", name="Edit").click()
        expect(self.page.get_by_label("Title:")).to_have_value('Punic Wars & "Hannibal"')
        self.page.get_by_label("Instant").check()
        expect(self.page.locator(".date-preview")).to_contain_text("Instant events cannot have an end date")
        self.page.get_by_label("Continuous").check()
        self.page.get_by_label("Date:").fill("264 BC - 146 BC")
        self.dialog.get_by_role("button", name="Save Changes").dblclick()
        expect(self.dialog).to_have_count(0)
        expect(self.toast("Event updated successfully!")).to_have_count(1)  # a double click saves once
        event.refresh_from_db()
        self.assertEqual(event.title, 'Punic Wars & "Hannibal"')
        self.assertEqual(event.start_timestamp_iso[:5], "-0263")  # there is a year 0: 1 BC

        event.start_timestamp_iso, event.end_timestamp_iso = day(-3000), day(3000)  # back in view
        event.save()
        self.open_page()
        self.close_sidebar()
        shown.click()
        self.dialog.get_by_role("button", name="Delete").click()
        self.dialog.get_by_role("button", name="Delete").click()  # the question whether to
        expect(shown).to_have_count(0)
        self.assertFalse(Event.objects.exists())
        self.assert_no_js_errors()

    def test_a_canvas_shows_the_events_of_its_searches_and_which_are_markers(self) -> None:
        canvas = Canvas.objects.create(name="Antiquity")
        search = SavedSearch.objects.create(name="Wars", query='title:"war"')
        for title in ("Trojan War", "Founding of Rome"):
            Event.objects.create(title=title, start_timestamp_iso=day(-3000), end_timestamp_iso=day(3000))
        self.open_page()
        timeline = self.page.locator("#timeline")
        expect(timeline).not_to_contain_text("Trojan War")

        self.page.locator(".saved-search-item input[type=checkbox]").click()
        expect(timeline).to_contain_text("Trojan War")
        expect(timeline).not_to_contain_text("Founding of Rome")
        self.assertTrue(CanvasSavedSearch.objects.filter(canvas=canvas, saved_search=search).exists())

        self.close_sidebar()
        event = self.page.locator(".timeline-event-type-continuous", has_text="Trojan War")
        event.click()
        self.dialog.get_by_role("button", name="Render as marker").click()
        expect(self.page.locator('.timeline-marker[title="Trojan War"]')).to_have_count(1)
        expect(event).to_have_count(0)
        self.assertEqual(EventCanvasOption.objects.get().rendering_type, "marker")

    @override_settings(FEEDBACK_GITHUB_TOKEN="ghp_test_token")
    def test_searching_and_moving_around(self) -> None:
        self.open_page()
        for name in ("Today", "Add Event", "Reset Positions"):
            expect(self.page.get_by_role("button", name=name)).to_be_visible()

        zoom = "window.stateManager.getState().viewport.pixelsPerMillisecond"
        before = self.page.evaluate(zoom)
        self.page.keyboard.press("Equal")
        zoomed = self.page.evaluate(zoom)
        self.assertGreater(zoomed, before)

        box = self.page.locator("input.search-bar-input")
        box.press_sequentially("actium+-=")  # typing leaves the zoom keys alone
        expect(box).to_have_value("actium+-=")
        self.assertEqual(self.page.evaluate(zoom), zoomed)

        self.page.click(".feedback-toggle")
        note = self.page.locator(".feedback-card textarea")
        expect(note).to_be_focused()
        note.press_sequentially("+-=")  # and so does a feedback note
        self.assertEqual(self.page.evaluate(zoom), zoomed)
        self.page.click(".feedback-close")

        self.page.evaluate("window.timelineApp.destroy()")
        self.page.locator("body").click(position={"x": 5, "y": 5})
        self.page.keyboard.press("Equal")
        self.assertEqual(self.page.evaluate(zoom), zoomed)

    def test_it_sits_in_babylons_page(self) -> None:
        self.set_viewport("desktop")
        self.open_page()
        overflow = (
            "[document.documentElement.scrollWidth - innerWidth, document.documentElement.scrollHeight - innerHeight]"
        )
        width, height = self.page.evaluate(overflow)
        self.assertLessEqual(width, 0)
        self.assertLessEqual(height, 0)
        self.assertTrue(self.page.evaluate("document.fonts.check(\"12px 'IBM Plex Sans'\")"))

        self.page.click("h2.site-title a")
        self.assertEqual(self.page.url, self.url(reverse("home")))
        self.page.click(".home-card >> text=Herodotus")
        self.assertEqual(self.page.url, self.url(reverse("herodotus:timeline")))

    def test_on_a_phone_the_timeline_goes_from_edge_to_edge(self) -> None:
        self.set_viewport("mobile")
        self.open_page()
        self.close_sidebar()
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
        self.assertLessEqual(self.page.evaluate("document.documentElement.scrollHeight - innerHeight"), 0)
        box = self.page.locator("#timeline").bounding_box()
        assert box is not None
        self.assertEqual((box["x"], box["width"]), (0, 375))
        for button in self.page.locator(".timeline-control-button").all():
            expect(button).to_be_in_viewport(ratio=1)


@browser_test
class TestTimelineWithFakeApi(TimelineCase):
    """Two canvases, each with one event named after it, unless a test's `override` answers."""

    def setUp(self) -> None:
        super().setUp()
        self.calls: list[tuple[str, str]] = []
        self.override: Callable[[str, str, dict[str, list[str]]], Reply | None] = lambda method, path, query: None
        self.page.route(re.compile(r"/herodotus/api/"), self.answer)

    @staticmethod
    def page_of(*rows: Reply) -> Reply:
        return {"json": {"count": len(rows), "next": None, "previous": None, "results": list(rows)}}

    @staticmethod
    def event(pk: int, title: str) -> Reply:
        return {
            "id": pk,
            "title": title,
            "description": "",
            "event_type": "continuous",
            "start_timestamp_iso": day(-3),
            "end_timestamp_iso": day(3),
            "rendering_type": "event",
        }

    def answer(self, route: Route) -> None:
        url = urlsplit(route.request.url)
        method, path, query = route.request.method, url.path.removeprefix("/herodotus/api"), parse_qs(url.query)
        self.calls.append((method, path))
        reply = self.override(method, path, query)
        if reply is None and path == "/canvases/":
            reply = self.page_of({"id": 1, "name": "Canvas One"}, {"id": 2, "name": "Canvas Two"})
        elif reply is None and path == "/events/":
            canvas = query.get("canvas_id", ["0"])[0]
            reply = self.page_of(self.event(100 + int(canvas), f"Event of canvas {canvas}"))
        route.fulfill(**(reply or self.page_of()))

    def test_a_refused_event_keeps_the_form_and_what_was_typed(self) -> None:
        self.override = lambda method, path, query: (
            {"status": 400, "json": {"title": ["Not allowed"]}} if method == "POST" else None
        )
        self.open_page()
        self.page.get_by_role("button", name="Add Event").click()
        self.page.get_by_label("Title:").fill("Roman province")
        date = self.page.get_by_label("Date:")
        date.fill("")
        date.press_sequentially("640 BC - 330 BC")
        expect(date).to_have_value("640 BC - 330 BC")

        self.dialog.get_by_role("button", name="Add Event").click()
        expect(self.dialog.locator(".form-error")).to_have_text("Failed to create event: title: Not allowed")
        expect(self.page.get_by_label("Title:")).to_have_value("Roman province")
        self.page.keyboard.press("Escape")
        expect(self.dialog).to_have_count(0)

    def test_deleting_a_canvas_asks_and_reports_a_failure_once(self) -> None:
        refusal: Reply = {"status": 400, "json": {"name": ["Canvas is locked"]}}
        replies: list[Reply] = [refusal, {"status": 204}]
        self.override = lambda method, path, query: replies.pop(0) if method == "DELETE" else None
        self.open_page()
        delete = self.canvases.filter(has_text="Canvas Two").locator(".delete")

        delete.click()
        self.dialog.get_by_role("button", name="Cancel").click()
        expect(self.dialog).to_have_count(0)
        self.assertNotIn("DELETE", [method for method, _ in self.calls])

        delete.click()
        self.dialog.get_by_role("button", name="Delete").click()
        expect(self.toast("Failed to delete canvas: name: Canvas is locked")).to_have_count(1)
        expect(self.canvases).to_have_count(2)

        delete.click()
        self.dialog.get_by_role("button", name="Delete").click()
        expect(self.toast("Canvas deleted successfully!")).to_have_count(1)
        expect(self.canvases).to_have_count(1)

    def test_a_slow_answer_for_the_previous_canvas_is_dropped(self) -> None:
        self.open_page()
        timeline = self.page.locator("#timeline")
        self.canvases.get_by_text("Canvas Two").click()
        expect(timeline).to_contain_text("Event of canvas 2")

        held: list[Route] = []
        self.page.route(re.compile(r"/events/\?.*canvas_id=1"), held.append)
        with self.page.expect_request(re.compile("canvas_id=1")):
            self.canvases.get_by_text("Canvas One").click()
        self.canvases.get_by_text("Canvas Two").click()
        self.page.wait_for_timeout(300)
        for route in held:
            route.fulfill(**self.page_of(self.event(1, "Event of canvas 1")))
        self.page.wait_for_timeout(300)
        expect(timeline).to_contain_text("Event of canvas 2")
        expect(timeline).not_to_contain_text("Event of canvas 1")

    def test_connecting_a_search_loads_the_events_once(self) -> None:
        connected: list[bool] = []

        def override(method: str, path: str, query: dict[str, list[str]]) -> Reply | None:
            if path == "/saved-searches/":
                return self.page_of({"id": 5, "name": "Wars", "query": "war", "canvases": [1] if connected else []})
            if path.endswith("/connect/"):
                connected.append(True)
                return {"status": 204}
            return None

        self.override = override
        self.open_page()
        self.canvases.get_by_text("Canvas One").click()
        expect(self.page.locator("#timeline")).to_contain_text("Event of canvas 1")  # (the page loads some by itself)
        loads = self.calls.count(("GET", "/events/"))
        with self.page.expect_response(re.compile(r"/events/\?.*canvas_id=1")):
            self.page.locator(".saved-search-item input[type=checkbox]").click()
        self.assertTrue(connected)
        self.page.wait_for_timeout(300)
        self.assertEqual(self.calls.count(("GET", "/events/")) - loads, 1)
