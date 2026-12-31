"""The app on your work laptop: what it sends, run in Chromium with a calendar made up here (CI has no Mac), and its part of
the pages."""

from datetime import datetime, time, timedelta
from typing import Any

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import expect

from planner.models import GoogleSync, Series, Step, WorkBlock
from planner.services import laptop, work_calendar
from planner.services.scheduler import replan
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


# A calendar as `openCalendar` gives it, over plain objects; `saved` is what was done to it
CALENDAR = """
events => {
  const saved = [];
  const id = (event) => event.uid;
  return window.calendar = {
    events, saved,
    find: (uid) => events.filter((event) => event.uid === uid),
    twin: (title, span) => events.find((e) => e.title === title && e.start === span.start && e.end === span.end)?.uid || "",
    create(wanted) {
      if (wanted.title === "broken") throw new Error("macOS refused to save the event.");
      saved.push(["create", wanted.title]);
      events.push({ uid: `new${events.length}`, title: wanted.title, start: wanted.start, end: wanted.end });
      return id(events.at(-1));
    },
    change(event, wanted) {
      saved.push(["change", event.uid]);
      Object.assign(event, { title: wanted.title, start: wanted.start, end: wanted.end });
    },
    remove(event) {
      saved.push(["remove", event.uid]);
      events.splice(events.indexOf(event), 1);
    },
  };
}
"""
RUN = """
([made, answers, pending]) => {
  const sent = [], store = { made, results: pending };
  const files = { made: () => store.made, pending: () => store.results, keep: (results, all) => { store.made = [...all]; store.results = results; } };
  let failed = "";
  try {
    converse({ version: 2, events: [{ id: "m" }] }, window.calendar, files, (report) => {
      sent.push(report);
      if (!answers.length) throw new Error("offline");
      return JSON.stringify(answers.shift());
    });
  } catch (error) { failed = error.message; }
  return { sent, failed, saved: window.calendar.saved, events: window.calendar.events, ...store };
}
"""


@browser_test
class WritingTests(BrowserTestCase):
    """The app's changes to the calendar: only of events that are its own, and only where Babylon thinks they are."""

    def setUp(self) -> None:
        super().setUp()
        self.page.goto("about:blank")
        self.page.add_script_tag(path=laptop.FILES / "sync.js")

    def converse(
        self,
        *answers: dict[str, Any],
        events: tuple[dict[str, Any], ...] = (),
        made: tuple[str, ...] = (),
        pending: tuple[dict[str, Any], ...] = (),
    ) -> dict[str, Any]:
        self.page.evaluate(CALENDAR, list(events))
        done: dict[str, Any] = self.page.evaluate(RUN, [list(made), list(answers), list(pending)])
        return done

    def put(self, uid: str = "", was: dict[str, Any] | None = None, **fields: Any) -> dict[str, Any]:
        return {
            "part": 1,
            "uid": uid,
            "title": "Thesis",
            "notes": "",
            "start": 10,
            "end": 20,
            "was": was or {},
        } | fields

    def test_it_makes_an_event_and_says_so(self) -> None:
        done = self.converse({"put": [self.put()]}, {"put": []})

        self.assertEqual(done["saved"], [["create", "Thesis"]])
        self.assertEqual(done["made"], ["new0"])
        self.assertEqual(done["sent"][1]["results"], [{"part": 1, "uid": "new0", "said": "done"}])
        self.assertEqual((done["sent"][1]["events"], done["results"]), ([], []))
        for report in done["sent"][1:]:
            laptop.Report.model_validate(report)

    def test_what_it_could_not_say_is_said_the_next_time(self) -> None:
        done = self.converse({"put": [self.put()]})

        said = [{"part": 1, "uid": "new0", "said": "done"}]
        self.assertEqual((done["failed"], done["results"], done["made"]), ("offline", said, ["new0"]))
        again = self.converse({}, pending=tuple(said))
        self.assertEqual((again["sent"][0]["results"], again["results"]), (said, []))

    def test_what_becomes_of_a_change(self) -> None:
        mine = {"uid": "a", "title": "Thesis", "start": 1, "end": 5}
        was = {"title": "Thesis", "start": 1, "end": 5}
        cases: dict[str, tuple[dict[str, Any], tuple[str, ...], dict[str, Any], str]] = {
            "its own": (mine, ("a",), was, "done"),
            "its own, which you renamed": (mine | {"title": "X"}, ("a",), was, "done"),
            "from an earlier installation": (mine, (), was, "done"),
            "somebody else's": (mine | {"title": "Planning"}, (), was, "foreign"),
            "moved in the meantime": (mine | {"start": 2}, ("a",), was, "stale"),
            "there already": (mine | {"start": 10, "end": 20}, ("a",), was, "done"),
            "repeating": (mine | {"repeats": True}, ("a",), was, "repeats"),
            "gone": (mine | {"uid": "b"}, ("a",), was, "gone"),
        }
        for name, (event, made, before, said) in cases.items():
            with self.subTest(name):
                done = self.converse({"put": [self.put("a", before)]}, {}, events=(event,), made=made)
                self.assertEqual(done["sent"][1]["results"][0]["said"], said)
                self.assertEqual(bool(done["saved"]), said == "done")
            with self.subTest(name, remove=True):
                asked = {"part": 1, "uid": "a", "was": before}
                done = self.converse({"remove": [asked]}, {}, events=(event,), made=made)
                expected = {"done": "removed", "gone": "removed"}.get(said, said)
                expected = "stale" if name == "there already" else expected
                self.assertEqual(done["sent"][1]["results"][0]["said"], expected)
                self.assertEqual(done["events"] == [], expected == "removed" and said != "gone")

    def test_an_event_made_in_a_run_that_broke_off_is_not_made_twice(self) -> None:
        event = {"uid": "a", "title": "Thesis", "start": 10, "end": 20}
        done = self.converse({"put": [self.put()]}, {}, events=(event,))
        self.assertEqual((done["saved"], done["made"]), ([], ["a"]))

        done = self.converse({"remove": [{"part": 1, "uid": "", "was": event}]}, {}, events=(event,))
        self.assertEqual(done["events"], [])

    def test_one_that_fails_does_not_stop_the_others_and_it_does_not_go_on_for_ever(self) -> None:
        answer = {"ask": ["gone"], "put": [self.put(title="broken"), self.put(part=2)]}
        done = self.converse(*[answer] * 9)

        said = [(result.get("part"), result["said"]) for result in done["sent"][1]["results"]]
        self.assertEqual(said, [(None, "gone"), (1, "failed"), (2, "done")])
        self.assertEqual(done["sent"][1]["results"][1]["why"], "macOS refused to save the event.")
        self.assertEqual(len(done["sent"]), 4)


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

    def test_a_project_is_marked_until_it_is_in_the_work_calendar(self) -> None:
        GoogleSync.objects.create(calendar_id="me@work.example.com", busy=True, synced_at=timezone.now())
        laptop.connect(self.user)
        self.page.clock.install()
        self.page.goto(self.url(reverse("planner:series_new") + "?kind=chain"))
        self.page.get_by_label("Title").fill("Thesis")
        self.page.get_by_label("Sync to work calendar").check()
        self.page.get_by_role("button", name="create").click()
        self.page.wait_for_url("**/series/*/")
        chain = Series.objects.get(kind="chain")
        self.assertTrue(chain.on_work_calendar)
        tomorrow = timezone.localtime() + timedelta(days=1)
        step = Step.objects.create(
            series=chain, position=1, title="Read", not_before=tomorrow.replace(hour=12, minute=0)
        )
        replan()

        self.page.goto(self.url(reverse("planner:week") + f"?start={tomorrow.date()}"))
        line = self.page.locator("#work-sync")
        expect(line).to_contain_text("1 change not in your work calendar yet. Your work laptop hasn't been heard yet.")
        block = self.page.locator(".week-event").filter(has_text="Read")
        expect(block.get_by_label("not in your work calendar yet")).to_be_visible()
        self.assert_accessible()

        part = step.parts.get()
        span = {"agreed_start": part.start, "agreed_end": part.end, "seen_start": part.start, "seen_end": part.end}
        WorkBlock.objects.create(part_id=part.pk, uid="a", title="Thesis", notes="Read", listed=True, **span)
        self.page.clock.run_for(31_000)

        expect(line).to_have_count(0)
        expect(block).to_be_visible()
        expect(block.get_by_label("not in your work calendar yet")).to_have_count(0)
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
