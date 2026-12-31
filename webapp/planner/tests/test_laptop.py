"""The titles of your work meetings: sent by the app on your work laptop (`services/laptop.py`), shown one by one in the
week (`services/meetings.py`), and read by the assistant only when you allow it."""

import json
import re
from datetime import datetime, timedelta
from html import unescape
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, SimpleTestCase, override_settings
from django.urls import reverse

from planner.models import BusyTime, GoogleSync, Label, Revision, Series, WorkBlock, WorkLaptop
from planner.services import config, editing, history, laptop, meetings, work_sync
from planner.services.scheduler import Occurrence, current
from webapp.harness import McpCase

from .dialogs import dialogs
from .helpers import NOW, FrozenClockMixin, at, hours_label
from .test_work_calendar import WORK, FakeWork, WorkCase


def event(number: int, start: datetime, title: str = "Planning", **fields: Any) -> dict[str, Any]:
    """A meeting as the app sends it: the `number`th of `FakeWork`."""
    return {"id": f"m{number}@google.com", "start": int(start.timestamp()), "title": title, "location": "", **fields}


class LaptopCase(WorkCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = get_user_model().objects.create_superuser("u", password="p")
        self.client.force_login(self.user)
        self.key = laptop.connect(self.user)

    def send(self, *events: dict[str, Any], key: str | None = None, **report: Any) -> Any:
        """What the app does: no session, and CSRF is checked."""
        return Client(enforce_csrf_checks=True).post(
            reverse("planner:laptop_report"),
            json.dumps({"version": laptop.VERSION, "events": list(events), **report}),
            content_type="application/json",
            headers={"Authorization": f"Bearer {self.key if key is None else key}"},
        )

    def titles(self) -> list[str]:
        return list(BusyTime.objects.values_list("title", flat=True))


class ReportTests(LaptopCase):
    def test_titles_and_locations_are_kept_with_the_meetings(self) -> None:
        self.read("7 10:00-11:00, 8 14:00-15:00")

        response = self.send(event(0, at(12, 7, 10), " Planning ", location="Room 1"))

        self.assertEqual((response.status_code, json.loads(response.content)), (200, {"received": 1, "refresh": True}))
        first, second = BusyTime.objects.all()
        self.assertEqual((first.title, first.location, second.title), ("Planning", "Room 1", ""))
        row = WorkLaptop.objects.get()
        self.assertEqual((row.seen_at, row.version, row.error), (NOW, laptop.VERSION, ""))
        self.assertFalse(Revision.objects.exists())

    def test_which_event_it_is(self) -> None:
        cases = {
            "the same": ([event(0, at(12, 7, 10))], "Planning"),
            "one occurrence that was changed": (
                [event(0, at(12, 7, 10), id="m0@google.com/RID=818326800")],
                "Planning",
            ),
            "moved since Google was read": ([event(0, at(12, 7, 12))], "Planning"),
            "other occurrences of a series": ([event(0, at(12, 7, 12)), event(0, at(12, 8, 12))], ""),
            "one that Google doesn't call busy": ([event(5, at(12, 7, 10))], ""),
        }
        self.read("7 10:00-11:00")
        for name, (events, title) in cases.items():
            with self.subTest(name):
                BusyTime.objects.update(title="")
                self.send(*events)
                self.assertEqual(self.titles(), [title])

    def test_two_meetings_at_one_time_keep_their_own(self) -> None:
        self.read("7 10:00-11:00, 7 10:00-11:00")

        self.send(event(1, at(12, 7, 10), "Second"), event(0, at(12, 7, 10), "First"))

        self.assertEqual(dict(BusyTime.objects.values_list("google_id", "title")), {"m0": "First", "m1": "Second"})

    def test_a_calendar_it_can_not_read_changes_no_titles(self) -> None:
        self.read("7 10:00-11:00")
        self.send(event(0, at(12, 7, 10)))

        self.send(error="macOS doesn't let it read your calendars.")

        self.assertEqual(self.titles(), ["Planning"])
        self.assertIn("doesn&#x27;t let it read", self.client.get(reverse("planner:settings")).content.decode())

    def test_only_its_own_key_opens_it(self) -> None:
        self.read("7 10:00-11:00")
        told = event(0, at(12, 7, 10))
        for name, key in (("none", ""), ("another", "wrong")):
            with self.subTest(name):
                self.assertEqual(self.send(told, key=key).status_code, 401)
        self.assertEqual(self.client.post(reverse("planner:laptop_report")).status_code, 401)  # a session doesn't
        old, self.key = self.key, laptop.connect(self.user)
        self.assertEqual(self.send(told, key=old).status_code, 401)
        self.assertEqual(self.titles(), [""])
        self.assertEqual(self.send(told).status_code, 200)

    def test_it_stops_with_the_access_of_its_person(self) -> None:
        ann = get_user_model().objects.create_user("ann")
        self.key = laptop.connect(ann)
        self.assertEqual(self.send().status_code, 401)

        ann.user_permissions.add(Permission.objects.get(codename="open_planner"))
        self.assertEqual(self.send().status_code, 200)

        get_user_model().objects.filter(pk=ann.pk).update(is_active=False)
        self.assertEqual(self.send().status_code, 401)

    def test_what_is_no_report_is_refused(self) -> None:
        cases: dict[str, dict[str, Any]] = {
            "no version": {"version": None},
            "no id": {"events": [{"start": 1}]},
            "a start that is no number": {"events": [{"id": "a", "start": "soon"}]},
        }
        for name, report in cases.items():
            with self.subTest(name):
                self.assertEqual(self.send(**report).status_code, 400)
        self.assertEqual(self.client.get(reverse("planner:laptop_report")).status_code, 405)

    def test_long_texts_are_cut(self) -> None:
        self.read("7 10:00-11:00")
        self.send(event(0, at(12, 7, 10), "x" * 2000))
        self.assertEqual(self.titles(), ["x" * laptop.LONGEST])


class RefreshTests(LaptopCase):
    def asked(self, age: timedelta, later: timedelta = timedelta(), **report: Any) -> bool:
        """Is it told to refresh, when Apple Calendar was last in step `age` before?"""
        now = NOW + later
        with patch("django.utils.timezone.now", return_value=now):
            answer = json.loads(self.send(synced=int((now - age).timestamp()), **report).content)
        return bool(answer.get("refresh"))

    def test_when_apple_calendar_is_refreshed(self) -> None:
        minute = timedelta(minutes=1)
        self.assertFalse(self.asked(4 * minute))
        self.assertFalse(self.asked(9 * minute, version=2))
        self.assertFalse(self.asked(9 * minute, error="no access"))
        self.assertTrue(self.asked(9 * minute))
        self.assertFalse(self.asked(9 * minute, later=minute))  # told a moment ago, whether it helped or not
        self.assertTrue(self.asked(15 * minute, later=6 * minute))

    def test_sooner_while_something_waits_for_it(self) -> None:
        WorkBlock.objects.create(part_id=1, uid="a", missing_since=NOW)
        minute = timedelta(minutes=1)
        self.assertFalse(self.asked(minute / 2))
        self.assertFalse(self.asked(2 * minute, refresh="not allowed"))
        self.assertTrue(self.asked(2 * minute))

    def test_the_settings_say_why_it_can_not(self) -> None:
        self.send(refresh="macOS says no.")
        self.assertIn("macOS says no.", self.client.get(reverse("planner:settings")).content.decode())
        self.send()
        self.assertNotIn("macOS says no.", self.client.get(reverse("planner:settings")).content.decode())


class ShownTests(LaptopCase):
    def each(self, now: datetime = NOW) -> list[Occurrence]:
        snapshot, plan = current(now)
        return [
            o
            for o in meetings.shown(plan.occurrences, snapshot.work)
            if o.series.kind == Series.Kind.BUSY and o.start < at(12, 8)
        ]

    def spans(self, now: datetime = NOW) -> list[tuple[str, datetime, datetime]]:
        return [(o.meeting.google_id if o.meeting else "", o.start, o.end) for o in self.each(now)]

    def test_each_meeting_is_on_its_own(self) -> None:
        self.read("7 10:00-11:00, 7 10:30-12:00, 7 12:00-13:00")

        self.assertEqual(
            self.spans(),
            [
                ("m0", at(12, 7, 10), at(12, 7, 11)),
                ("m1", at(12, 7, 10, 30), at(12, 7, 12)),
                ("m2", at(12, 7, 12), at(12, 7, 13)),
            ],
        )

    def test_an_invitation_and_a_day_off_leave_nothing_of_it(self) -> None:
        self.read("7 10:00-11:00, 7 14:00-15:00")
        self.invite(at(12, 7, 10))
        self.assertEqual(self.spans(), [("m1", at(12, 7, 14), at(12, 7, 15))])

        label = hours_label(at(12, 7, 9).time(), at(12, 7, 17).time())
        config.set_work_hours(label)
        editing.skip_occurrence(label.times.get(), at(12, 7, 9))
        self.assertEqual(self.spans(), [])

    def test_only_the_meeting_that_overlaps_says_so(self) -> None:
        self.read("7 10:00-11:00, 7 11:00-12:00")
        trip = Series.objects.create(
            title="Trip", kind="single", start=at(12, 7, 11, 30), duration_minutes=60, priority=99
        )

        first, second = self.each()

        self.assertEqual((first.overlaps, first.why), ((), ""))
        self.assertEqual(second.why, "overlaps Trip 11:30-12:00")
        self.assertEqual(second.overlaps, ((at(12, 7, 11, 30), at(12, 7, 12), trip.title),))

    def test_hours_taken_to_be_safe_are_no_meeting(self) -> None:
        self.read("7 10:00-11:00")
        GoogleSync.objects.update(synced_at=NOW - timedelta(hours=5))

        self.assertEqual([o.meeting is None for o in self.each()], [o.assumed for o in self.each()])

    def test_the_week_and_its_dialog(self) -> None:
        self.read("7 10:00-11:00, 7 14:00-15:00")
        self.send(event(0, at(12, 7, 10), "Planning <b>", location="Room 1"))

        page = self.client.get(reverse("planner:week")).content.decode()

        self.assertIn("Planning &lt;b&gt;", page)
        self.assertNotIn("Planning <b>", page)
        titled, untitled = [d for d in dialogs(page).values() if d.get("series") == "Work calendar"]
        self.assertEqual(titled["meeting"], {"title": "Planning <b>", "location": "Room 1"})
        self.assertEqual(titled["google_url"], "https://www.google.com/calendar/event?eid=m0")
        self.assertNotIn("meeting", untitled)
        self.assertNotIn("move", titled)


class SettingsTests(LaptopCase):
    def page(self) -> str:
        return self.client.get(reverse("planner:settings")).content.decode()

    def test_connecting_shows_a_command_that_fetches_the_installer(self) -> None:
        page = unescape(self.client.post(reverse("planner:laptop_connect")).content.decode())

        found = re.search(r"curl -fsSL -H '(Authorization): (Bearer \S+)' 'http://testserver(\S+)' \| bash", page)
        assert found is not None
        response = Client().get(found[3], headers={found[1]: found[2]})
        script = response.content.decode()
        self.assertEqual(response.status_code, 200)
        self.assertIn(f"CALENDAR={WORK}", script)
        self.assertIn("ADDRESS=http://testserver/planner/laptop/\n", script)
        self.assertIn("function run()", script)
        self.assertNotIn("@@", script)
        self.assertEqual(Client().get(found[3]).status_code, 401)
        self.assertNotIn(found[2].removeprefix("Bearer "), self.page())
        self.assertEqual(self.send().status_code, 401)  # the one connected before

    @override_settings(GOOGLE_WORK_CALENDAR_ID="it's $(me)")
    def test_the_calendars_name_can_not_break_the_script(self) -> None:
        self.assertIn("""CALENDAR='it'"'"'s $(me)'\n""", laptop.installer("key", "https://x.example/"))

    def test_it_says_how_far_it_is(self) -> None:
        self.read("7 10:00-11:00, 8 10:00-11:00, 30 10:00-11:00")
        self.assertIn("none yet", self.page())

        self.send(event(0, at(12, 7, 10)))

        self.assertIn("1 of 2 meetings", self.page())
        self.assertIn("Mon 7 Dec, 07:00", self.page())
        self.assertNotIn("newer one", self.page())

    def test_an_older_app_is_said(self) -> None:
        self.send()

        with patch.object(laptop, "VERSION", laptop.VERSION + 1):
            self.assertIn("newer one", self.page())

    def test_disconnecting_forgets_the_key_and_the_titles(self) -> None:
        self.read("7 10:00-11:00")
        self.send(event(0, at(12, 7, 10), location="Room 1"))

        self.client.post(reverse("planner:laptop_disconnect"))

        row = BusyTime.objects.get()
        self.assertEqual((row.title, row.location, row.start), ("", "", at(12, 7, 10)))
        self.assertEqual(self.send().status_code, 401)
        self.assertIn("connect a work laptop", self.page())

    def test_without_a_work_calendar_there_is_nothing_to_connect(self) -> None:
        with override_settings(GOOGLE_WORK_CALENDAR_ID=""):
            work_sync.sync(NOW)
            self.assertFalse(WorkLaptop.objects.exists())
            self.client.post(reverse("planner:laptop_connect"))
            self.assertFalse(WorkLaptop.objects.exists())
            self.assertNotIn("Work laptop", self.page())

    def test_undo_leaves_the_titles(self) -> None:
        self.read("7 10:00-11:00")
        with history.recorded("added a label"):
            Label.objects.create(name="Evenings")
        self.send(event(0, at(12, 7, 10)))

        history.undo()

        self.assertEqual(self.titles(), ["Planning"])


class AssistantTests(FrozenClockMixin, McpCase):
    def test_it_reads_titles_only_when_you_allow_it(self) -> None:
        google = FakeWork()
        google.times = [(at(12, 7, 10), at(12, 7, 11)), (at(12, 7, 11), at(12, 7, 12))]
        with override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_WORK_CALENDAR_ID=WORK):
            with patch("planner.services.work_sync.client", return_value=google):
                work_sync.sync(NOW)
            BusyTime.objects.filter(google_id="m0").update(title="Planning", location="Room 1")

            plan = self.text("planner_plan")
            self.assertNotIn("Planning", plan)
            self.assertIn("2026-12-07 10:00\t2026-12-07 12:00", plan)

            self.client.force_login(self.user)
            self.client.post(reverse("planner:meeting_titles"), {"allowed": "on"})
            plan = self.text("planner_plan")
            self.assertIn("2026-12-07 10:00\t2026-12-07 11:00\t60", plan)
            self.assertIn("Planning", plan)
            self.assertIn("Work calendar", plan)  # the one without a title
            self.assertNotIn("Room 1", plan)

            self.client.post(reverse("planner:meeting_titles"))
            self.assertNotIn("Planning", self.text("planner_plan"))


class AppFilesTests(SimpleTestCase):
    def test_the_app_and_babylon_agree(self) -> None:
        source = (laptop.FILES / "sync.js").read_text()
        numbers = {name: int(value) for name, value in re.findall(r"\b(VERSION|DAYS_AHEAD) = (\d+)", source)}

        self.assertEqual(numbers, {"VERSION": laptop.VERSION, "DAYS_AHEAD": laptop.AHEAD.days})
