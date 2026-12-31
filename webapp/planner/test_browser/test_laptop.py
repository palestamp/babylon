"""The app on your work laptop: what it sends, run in Chromium with a calendar made up here (CI has no Mac), and its part of
the pages."""

from datetime import datetime, time, timedelta
from typing import Any

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from planner.models import GoogleSync
from planner.services import laptop, work_calendar
from webapp.harness import BrowserTestCase, browser_test

EVENT = {"id": "a@google.com", "start": 1, "title": " Planning ", "location": "", "availability": 0, "status": 1}


@browser_test
class SyncScriptTests(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.page.goto("about:blank")
        self.page.add_script_tag(path=laptop.FILES / "sync.js")

    def sent(self, *events: dict[str, Any]) -> dict[str, Any]:
        found: dict[str, Any] = self.page.evaluate("events => reportOf(events)", [{**EVENT, **e} for e in events])
        return found

    def test_what_is_sent_is_a_report_babylon_takes(self) -> None:
        sent = self.sent({"declined": False, "notes": "secret"})

        meeting = {"id": "a@google.com", "start": 1, "title": "Planning", "location": ""}
        self.assertEqual(sent, {"version": laptop.VERSION, "events": [meeting]})
        laptop.Report.model_validate(sent)

    def test_what_takes_no_time_is_not_sent(self) -> None:
        self.assertEqual(self.sent({"availability": 1}, {"status": 3}, {"declined": True}, {"id": ""})["events"], [])

    def test_links_are_taken_out_of_a_location(self) -> None:
        cases = {
            "https://meet.example.com/abc?pwd=1": "",
            "Room 1, https://meet.example.com/abc": "Room 1",
            "https://meet.example.com/abc; Room 1 (2nd floor)": "Room 1 (2nd floor)",
            "Room 1, https://meet.example.com/abc, Office": "Room 1, Office",
            "us02web.zoom.us/j/123": "",
            "www.example.com": "",
            "zoommtg://zoom.us/join?confno=1": "",
            "Damrak 1, 1012 LG Amsterdam": "Damrak 1, 1012 LG Amsterdam",
            "Meeting room A/B": "Meeting room A/B",
        }
        for given, left in cases.items():
            with self.subTest(given):
                self.assertEqual(self.page.evaluate("text => withoutLinks(text)", given), left)

    def test_what_it_says_of_an_answer(self) -> None:
        for answer, problem, said in (
            ('{"received": 3}', "", "Babylon received 3 meetings."),
            ('{"received": 0}', "no access", "no access"),
            ('{"error": "no key"}', "no access", "no key"),
            ("<html>", "", "Babylon gave an answer it doesn't understand: <html>"),
        ):
            with self.subTest(answer, problem=problem):
                self.assertEqual(self.page.evaluate("given => inWords(...given)", [answer, problem]), said)


@browser_test
@override_settings(GOOGLE_WORK_CALENDAR_ID="me@work.example.com")
class LaptopPageTests(BrowserTestCase):
    def test_meetings_side_by_side_with_their_titles(self) -> None:
        tomorrow = timezone.localdate() + timedelta(days=1)
        noon = datetime.combine(tomorrow, time(12), tzinfo=timezone.get_current_timezone())
        GoogleSync.objects.create(calendar_id="me@work.example.com", busy=True, synced_at=timezone.now())
        for number, (title, location) in enumerate((("Planning", "Room 1"), ("Interview", ""))):
            work_calendar.series().busy_times.create(
                start=noon + timedelta(minutes=30 * number),
                end=noon + timedelta(hours=2),
                google_id=f"m{number}",
                link=f"https://www.google.com/calendar/event?eid=m{number}",
                title=title,
                location=location,
            )

        self.page.goto(self.url(reverse("planner:week") + f"?start={tomorrow.isoformat()}"))
        blocks = self.page.locator(".week-event.google")
        expect(blocks).to_have_count(2)
        blocks.filter(has_text="Planning").click()

        dialog = self.page.locator(".week-detail:visible")
        expect(dialog.get_by_role("heading")).to_have_text("Planning")
        expect(dialog).to_contain_text("Work calendar")
        expect(dialog).to_contain_text("Room 1")
        expect(dialog.get_by_role("link", name="open in Google Calendar")).to_have_attribute(
            "href", "https://www.google.com/calendar/event?eid=m0"
        )
        self.assert_no_js_errors()

    def test_connecting_and_disconnecting(self) -> None:
        self.page.goto(self.url(reverse("planner:settings")))
        self.page.get_by_role("button", name="connect a work laptop").click()
        expect(self.page.locator(".laptop-command")).to_contain_text("| bash")
        self.assert_accessible()
        self.page.set_viewport_size({"width": 320, "height": 700})
        wide = self.page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        self.assertLessEqual(wide, 0)

        self.page.get_by_role("link", name="settings").first.click()
        expect(self.page.get_by_text("none yet")).to_be_visible()
        self.page.get_by_label("The assistant may read the titles").check()
        self.page.locator(".planner-titles button").click()
        expect(self.page.get_by_label("The assistant may read the titles")).to_be_checked()
        self.page.get_by_role("button", name="disconnect and delete titles").click()
        expect(self.page.get_by_role("button", name="connect a work laptop")).to_be_visible()
        self.assert_no_js_errors()
