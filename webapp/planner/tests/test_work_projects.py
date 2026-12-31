"""Projects in your work calendar, both ways (`services/work_projects.py`), with a laptop and a Google that behave like
the real ones: `Laptop` does what `sync.js` does, `Calendars` lets changes reach the other side when a test says so."""

import contextlib
import json
import os
import random
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from planner.forms import SeriesForm, with_defaults
from planner.google.client import Meeting
from planner.models import BusyTime, GoogleSync, KeptFree, Revision, Series, Step, StepPart, WorkBlock
from planner.services import editing, history, laptop, work_projects, work_sync
from planner.services.retention import purge
from planner.services.scheduler import current, current_synced, replan

from .dialogs import dialogs
from .helpers import NOW, at, make_chain
from .test_work_calendar import FakeWork, WorkCase

Span = tuple[datetime, datetime]


@dataclass
class Event:
    uid: str
    title: str
    start: datetime
    end: datetime
    notes: str = ""
    free: bool = False
    repeats: bool = False
    changed: datetime = NOW

    @property
    def span(self) -> Span:
        return self.start, self.end


@dataclass
class Calendars(FakeWork):
    """The work calendar in Google and the copy of it on the laptop."""

    google: dict[str, Event] = field(default_factory=dict)
    copy: dict[str, Event] = field(default_factory=dict)
    synced: datetime = NOW
    made: int = 0
    base: dict[str, Event] = field(default_factory=dict)  # what the copy was made from

    def __post_init__(self) -> None:
        super().__init__()

    def meetings(self, calendar: str, begin: datetime, end: datetime, tz: tzinfo) -> list[Meeting]:
        super().meetings(calendar, begin, end, tz)  # (it may fail)
        return [
            Meeting(key, e.uid, e.start.astimezone(UTC), e.end.astimezone(UTC), "", e.changed)
            for key, e in self.google.items()
            if not e.free and e.end > begin and e.start < end
        ]

    def push(self) -> None:
        """What the laptop wrote reaches Google, but not over something newer."""
        for uid in self.copy.keys() | self.base.keys():
            mine, base = self.copy.get(uid), self.base.get(uid)
            if mine == base or self.google.get(uid) != base:
                continue
            if mine is None:
                del self.google[uid]
                del self.base[uid]
            else:
                self.google[uid], self.base[uid] = replace(mine), replace(mine)

    def pull(self, now: datetime) -> None:
        """Apple Calendar is refreshed."""
        self.push()
        self.copy = {uid: replace(event) for uid, event in self.google.items()}
        self.base = {uid: replace(event) for uid, event in self.google.items()}
        self.synced = now

    def meeting(self, span: Span) -> str:
        self.made += 1
        uid = f"meeting{self.made}@google.com"
        for events in (self.google, self.copy, self.base):
            events[uid] = Event(uid, "Planning", *span)
        return uid


class ProjectCase(WorkCase):
    def setUp(self) -> None:
        super().setUp()
        self.calendars = Calendars()
        patcher = patch("planner.services.work_sync.client", return_value=self.calendars)
        patcher.start()
        self.addCleanup(patcher.stop)
        clock = patch("django.utils.timezone.now", return_value=NOW)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.user = get_user_model().objects.create_superuser("u", password="p")
        self.client.force_login(self.user)
        self.key = laptop.connect(self.user)
        self.now = NOW
        self.own: set[str] = set()  # the ids the app made
        self.touched: set[str] = set()
        self.pushes = True  # what is written reaches Google at once
        self.pending: list[dict[str, Any]] = []  # results that wait for the next run
        self.sync()

    def later(self, **length: float) -> None:
        self.now += timedelta(**length)
        self.clock.return_value = self.now

    def project(self, steps: int = 1, **fields: Any) -> Series:
        chain = make_chain(steps, **{"title": "Thesis", "on_work_calendar": True, **fields})
        replan(self.now)
        return chain

    def part(self, position: int = 1) -> StepPart:
        return StepPart.objects.get(step__position=position)

    def place(self, start: datetime, position: int = 1) -> None:
        editing.place_part(self.part(position), start)

    # --- the laptop

    def post(self, **report: Any) -> dict[str, Any]:
        response = Client().post(
            reverse("planner:laptop_report"),
            json.dumps({"version": laptop.VERSION, "synced": int(self.calendars.synced.timestamp()), **report}),
            content_type="application/json",
            headers={"Authorization": f"Bearer {self.key}"},
        )
        self.assertEqual(response.status_code, 200)
        answer: dict[str, Any] = response.json()
        return answer

    def carry_out(self, answer: dict[str, Any]) -> list[dict[str, Any]]:
        results = []
        copy = self.calendars.copy
        for uid in answer.get("ask", []):
            event = copy.get(uid)
            where = {} if event is None else {"start": _seconds(event.start), "end": _seconds(event.end)}
            results.append({"uid": uid, "said": "gone" if event is None else "there", **where})
        for wanted in answer.get("remove", []):
            result = {"part": wanted["part"], "uid": wanted["uid"], "said": "removed"}
            event = copy.get(wanted["uid"])
            if event is not None:
                if (_seconds(event.start), _seconds(event.end)) == (wanted["was"]["start"], wanted["was"]["end"]):
                    self.touched.add(event.uid)
                    del copy[event.uid]
                else:
                    result["said"] = "stale"
            results.append(result)
        return results + [self._put(wanted) for wanted in answer.get("put", [])]

    def _put(self, wanted: dict[str, Any]) -> dict[str, Any]:
        copy, uid = self.calendars.copy, wanted["uid"]
        start, end = (datetime.fromtimestamp(wanted[name], UTC) for name in ("start", "end"))
        text = {"title": wanted["title"], "notes": wanted["notes"]}
        if not uid:
            same = [e.uid for e in copy.values() if (e.title, e.start, e.end) == (wanted["title"], start, end)]
            if not same:
                self.calendars.made += 1
                same = [f"ours{self.calendars.made}@google.com"]
                copy[same[0]] = Event(same[0], start=start, end=end, changed=self.now, **text)
            self.own.add(same[0])
            return {"part": wanted["part"], "uid": same[0], "said": "done"}
        event, was = copy.get(uid), wanted["was"]
        if event is None:
            return {"part": wanted["part"], "uid": uid, "said": "gone"}
        there = {(was.get("start"), was.get("end")), (wanted["start"], wanted["end"])}
        if "start" in was and (_seconds(event.start), _seconds(event.end)) not in there:
            return {"part": wanted["part"], "uid": uid, "said": "stale"}
        self.touched.add(uid)
        copy[uid] = replace(event, start=start, end=end, changed=self.now, **text)
        return {"part": wanted["part"], "uid": uid, "said": "done"}

    def run_laptop(self) -> None:
        """One run of the app."""
        for _ in range(4):
            answer = self.post(results=self.pending)
            self.pending = []
            if not any(answer.get(name) for name in ("put", "remove", "ask")):
                break
            self.pending = self.carry_out(answer)
            if self.pushes:
                self.calendars.push()

    def settle(self, minutes: int = 6) -> None:
        """Time for both sides to see each other: the laptop runs, and Google is read."""
        for _ in range(2):
            self.run_laptop()
            self.later(minutes=minutes / 2)
            work_sync.sync(self.now)

    def events(self) -> list[tuple[str, Span]]:
        """Our events in Google."""
        ours = [e for e in self.calendars.google.values() if e.uid in self.own]
        return sorted(((e.title, e.span) for e in ours), key=lambda event: event[1])

    def ours(self) -> Event:
        (event,) = [e for e in self.calendars.google.values() if e.uid in self.own]
        return event

    def move_there(self, start: datetime, minutes: int = 60) -> None:
        event = self.ours()
        event.start, event.end = start, start + timedelta(minutes=minutes)
        event.changed = self.now

    def state(self) -> work_projects.Status:
        snapshot, _ = current(self.now)
        return work_projects.status(snapshot, self.now)


def _seconds(moment: datetime) -> int:
    return int(moment.timestamp())


class SyncTests(ProjectCase):
    def test_a_projects_parts_get_events_and_take_no_time_twice(self) -> None:
        self.project(2)
        Step.objects.filter(position=1).update(description="Read chapter 1")
        self.assertEqual(self.state().count, 2)

        self.settle()

        parts = list(StepPart.objects.order_by("start"))
        self.assertEqual(self.events(), [("Thesis", (part.start, part.end)) for part in parts])
        self.assertEqual(
            sorted(e.notes for e in self.calendars.google.values()), ["Step 1\n\nRead chapter 1", "Step 2"]
        )
        self.assertFalse(BusyTime.objects.exists())
        self.assertEqual(self.state().count, 0)
        self.assertEqual(self.post().get("put"), [])

    def test_an_event_google_lists_before_the_laptop_told_its_id_is_no_meeting(self) -> None:
        self.project()
        before = self.part().start
        self.carry_out(self.post())  # the results get lost
        self.calendars.push()
        self.sync(self.now)

        self.assertFalse(BusyTime.objects.exists())
        self.assertEqual(self.part().start, before)

        self.later(seconds=30)
        self.assertEqual(self.post()["put"], [])  # that run may still be at it
        self.later(seconds=40)
        self.settle()
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(self.state().count, 0)

    def test_only_two_weeks_ahead(self) -> None:
        self.project(not_before=at(12, 28))
        self.settle()
        self.assertEqual(self.events(), [])
        self.later(days=8)
        self.settle()
        self.assertEqual(len(self.events()), 1)

    def test_what_moves_here_moves_there(self) -> None:
        self.project()
        self.settle()

        self.place(at(12, 9, 20))
        self.assertEqual(self.state().parts, {self.part().pk})
        self.settle()

        self.assertEqual(self.events(), [("Thesis", (at(12, 9, 20), at(12, 9, 21)))])
        self.assertEqual(self.state().count, 0)

    def test_a_new_name_goes_there(self) -> None:
        chain = self.project()
        self.settle()
        Series.objects.filter(pk=chain.pk).update(title="Book")
        self.assertEqual(self.state().count, 1)
        self.settle()
        self.assertEqual(self.ours().title, "Book")
        self.assertEqual(self.state().count, 0)

    def test_what_is_moved_there_is_pinned_here_and_can_be_undone(self) -> None:
        self.project()
        self.settle()
        first = self.part().start

        self.move_there(at(12, 10, 14), minutes=90)
        self.sync(self.now)  # without the laptop

        part = self.part()
        self.assertEqual((part.start, part.end, part.pinned), (at(12, 10, 14), at(12, 10, 15, 30), True))
        self.assertEqual(Step.objects.get().duration_minutes, 90)
        self.assertEqual(self.state().count, 0)

        self.assertEqual(history.undo(), "followed your work calendar")
        self.assertEqual(self.part().start, first)
        self.calendars.pull(self.now)
        self.settle()
        self.assertEqual(self.events(), [("Thesis", (first, first + timedelta(hours=1)))])

    def test_a_move_that_can_not_be_goes_back_and_says_why(self) -> None:
        self.project(2)
        self.place(at(12, 8, 18), 1)
        self.place(at(12, 9, 18), 2)
        self.settle()
        second = next(e for e in self.calendars.google.values() if e.start == at(12, 9, 18))

        second.start, second.end, second.changed = at(12, 7, 18), at(12, 7, 19), self.now  # before step 1
        self.calendars.pull(self.now)
        self.sync(self.now)

        self.assertIn("Step 1 is pinned until Tue 8 Dec 19:00", self.state().refusals[0].text)
        self.settle()
        self.assertEqual([span[0] for _, span in self.events()], [at(12, 8, 18), at(12, 9, 18)])

        page = self.client.get(reverse("planner:week")).content.decode()
        self.assertIn("It was put back in your work calendar.", page)
        self.client.post(reverse("planner:work_refusal_seen", args=(self.state().refusals[0].pk,)))
        self.assertEqual(self.state().refusals, ())

    def test_moved_on_both_sides_the_later_one_by_hand_wins(self) -> None:
        self.project()
        self.settle()
        self.move_there(at(12, 10, 14))
        self.calendars.pull(self.now)
        self.later(minutes=1)
        self.place(at(12, 11, 20))

        self.settle()

        self.assertEqual(self.events(), [("Thesis", (at(12, 11, 20), at(12, 11, 21)))])
        self.assertEqual(self.part().start, at(12, 11, 20))

    def test_deleted_there_the_time_stays_free_and_the_work_goes_elsewhere(self) -> None:
        self.project()
        self.settle()
        was = self.part().start
        self.calendars.google.clear()
        self.sync(self.now)
        self.assertEqual(self.part().start, was)  # it may be marked as free: the laptop has to say

        self.run_laptop()  # its copy is from before
        self.assertEqual(self.part().start, was)
        self.assertEqual(self.state().problems, (work_projects.REFRESH,))

        self.later(minutes=1)
        self.calendars.pull(self.now)
        self.settle()

        self.assertEqual([(k.start, k.end) for k in KeptFree.objects.all()], [(was, was + timedelta(hours=1))])
        part = self.part()
        self.assertGreaterEqual(part.start, was + timedelta(hours=1))
        self.assertEqual(self.events(), [("Thesis", (part.start, part.end))])
        page = self.client.get(reverse("planner:week"), {"start": was.date().isoformat()}).content.decode()
        (kept,) = [d["kept"] for d in dialogs(page).values() if "kept" in d]
        self.assertIn("Kept free", page)

        self.client.post(kept["url"], {"start": kept["start"]})
        self.assertFalse(KeptFree.objects.exists())
        self.assertEqual(self.part().start, was)

    def test_marked_as_free_it_stays(self) -> None:
        self.project()
        self.settle()
        was = self.part().start
        self.ours().free = True
        self.sync(self.now)
        self.later(minutes=1)
        self.calendars.pull(self.now)
        self.settle()

        self.assertEqual((self.part().start, KeptFree.objects.count(), self.state().count), (was, 0, 0))

        self.place(at(12, 9, 20))
        self.settle()
        self.assertEqual(self.ours().start, at(12, 9, 20))
        self.assertEqual(self.state().count, 0)

    def test_what_is_no_longer_wanted_goes(self) -> None:
        for name in ("unticked", "deleted", "finished early"):
            with self.subTest(name):
                chain = self.project()
                self.settle()
                self.assertEqual(len(self.events()), 1)
                if name == "unticked":
                    Series.objects.filter(pk=chain.pk).update(on_work_calendar=False)
                elif name == "deleted":
                    editing.delete_series(chain)
                else:
                    editing.set_done(Step.objects.get(), True, self.now)
                self.settle()
                self.assertEqual(self.events(), [])
                self.assertFalse(WorkBlock.objects.exists())
                Series.objects.exclude(kind="busy").delete()

    def test_missed_work_moves_and_what_is_over_stays(self) -> None:
        chain = self.project(2)
        self.settle()
        first = self.part(1).end
        self.later(seconds=(first - self.now).total_seconds() + 60)
        self.settle()
        self.assertGreaterEqual(self.events()[0][1][0], first)

        at_work = self.part(1)
        self.later(seconds=(at_work.end - self.now).total_seconds())
        editing.set_done(chain.steps.get(position=1), True, self.now)
        self.settle()
        self.assertIn((at_work.start, at_work.end), [span for _, span in self.events()])
        self.assertEqual(len(self.events()), 2)

    def test_nothing_is_written_by_an_old_picture(self) -> None:
        self.project()
        self.settle()
        self.place(at(12, 9, 20))
        self.later(minutes=5)
        self.calendars.failure = work_sync.GoogleError("Google is down.")
        with self.assertLogs("planner.services.work_sync", "WARNING"):
            self.assertNotIn("put", self.post())
            asked = len(self.calendars.asked)
            self.later(seconds=10)
            self.post()
            self.assertEqual(len(self.calendars.asked), asked)  # not again at once
            self.later(minutes=1)
            self.post()
            self.assertEqual(len(self.calendars.asked), asked + 1)

    def test_what_was_written_is_soon_seen_in_google(self) -> None:
        self.project()
        self.later(seconds=70)
        self.run_laptop()
        asked = len(self.calendars.asked)
        self.assertEqual(self.state().count, 1)

        for _ in range(7):  # (the worker reads Google only every 5 minutes)
            self.later(seconds=10)
            self.run_laptop()

        self.assertEqual(self.state().count, 0)
        self.assertEqual(len(self.calendars.asked), asked + 1)

    def test_a_laptop_that_is_behind_changes_nothing_and_says_what_to_do(self) -> None:
        self.project()
        self.settle()
        self.move_there(at(12, 10, 14))
        self.sync(self.now)
        self.later(minutes=1)
        self.place(at(12, 11, 20))

        self.pushes = False
        self.run_laptop()
        self.assertEqual(self.state().problems, (work_projects.REFRESH,))
        self.assertIn("press Cmd+R", self.client.get(reverse("planner:week")).content.decode())

        self.pushes = True
        self.calendars.pull(self.now)
        self.settle()
        self.assertEqual(self.ours().start, at(12, 11, 20))
        self.assertEqual(self.state(), work_projects.Status())

    def test_one_you_made_repeat_is_ours_once(self) -> None:
        self.project()
        self.settle()
        ours = self.ours()
        again = replace(ours, start=ours.start + timedelta(days=7), end=ours.end + timedelta(days=7))
        self.calendars.google["again"] = again
        self.assertEqual(again.uid, ours.uid)
        self.sync(self.now)
        self.assertEqual(BusyTime.objects.count(), 1)
        self.assertEqual(self.part().start, ours.start)

    def test_an_old_app_is_not_asked_to_write(self) -> None:
        self.project()
        self.assertEqual(self.post(version=1), {"received": 0})
        page = self.client.get(reverse("planner:week")).content.decode()
        self.assertIn("1 change not in your work calendar yet.", page)
        self.assertIn("too old to write", page)

    def test_old_blocks_are_forgotten(self) -> None:
        self.project()
        self.settle()
        KeptFree.objects.create(start=at(12, 7, 9), end=at(12, 7, 10))
        purge(self.now + timedelta(days=60))
        self.assertFalse(WorkBlock.objects.exists() or KeptFree.objects.exists())


class FormTests(ProjectCase):
    def test_the_box_is_for_projects_with_a_work_calendar(self) -> None:
        chain = self.project()
        self.assertIn("on_work_calendar", SeriesForm(instance=chain).fields)
        form = with_defaults(SeriesForm, {"title": "Book"}, chain)  # (what the assistant's changes go through)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save().on_work_calendar)
        event = with_defaults(
            SeriesForm,
            {"title": "x", "kind": "single", "start": NOW, "duration_minutes": 30, "on_work_calendar": True},
        )
        self.assertTrue(event.is_valid(), event.errors)
        self.assertFalse(event.save().on_work_calendar)
        with self.settings(GOOGLE_WORK_CALENDAR_ID=""):
            self.assertNotIn("on_work_calendar", SeriesForm(instance=chain).fields)


class SimulationTests(ProjectCase):
    """Random changes on both sides, with a laptop that is behind, lost answers and slow deliveries: once it is quiet both
    say the same, there is one event per part, and nobody else's event was touched."""

    def test_both_sides_end_up_the_same(self) -> None:
        for seed in range(12 * int(os.environ.get("FUZZ", "1"))):
            with self.subTest(seed=seed):
                self.now = NOW
                self.later()
                Series.objects.exclude(kind="busy").delete()
                for model in (WorkBlock, KeptFree, Revision, BusyTime, GoogleSync):
                    model._default_manager.all().delete()
                self.calendars.google.clear()
                self.calendars.copy.clear()
                self.calendars.base.clear()
                self.own.clear()
                self.touched.clear()
                self.pending = []
                self.calendars.synced = NOW
                self.sync()
                self._simulate(random.Random(seed))

    def _simulate(self, dice: random.Random) -> None:
        self.project(3)
        foreign = {self.calendars.meeting((at(12, 20 + n, 9), at(12, 20 + n, 10))): n for n in range(3)}
        for _ in range(14):
            self._something(dice)
            self.later(seconds=dice.choice((10, 10, 30, 60, 180, 420)))
        self.pushes = True
        self.calendars.push()
        self.later(hours=24 - self.now.astimezone(UTC).hour + 6)  # a morning, with nothing going on
        for _ in range(4):
            self.later(minutes=11)
            self.calendars.pull(self.now)
            self.settle()

        current_synced(self.now)
        parts = StepPart.objects.filter(done_at=None, no_room=False)
        self.assertEqual(self.events(), sorted((("Thesis", (p.start, p.end)) for p in parts), key=lambda e: e[1]))
        self.assertEqual(self.state().count, 0)
        self.assertFalse(self.touched & foreign.keys())
        self.assertEqual(BusyTime.objects.count(), 3)

    def _something(self, dice: random.Random) -> None:
        start = at(12, dice.randint(9, 16), dice.randint(8, 21), dice.choice((0, 30)))
        ours = [e for e in self.calendars.google.values() if e.uid in self.own]
        what = dice.choice(
            ("run", "run", "run", "lost", "broken", "read", "read", "pull", "push", "here", "there", "delete")
        )
        self.pushes = dice.random() < 0.7
        if what == "run":
            self.run_laptop()
        elif what == "lost":  # it can't say what it did until the next run
            self.pending = self.carry_out(self.post(results=self.pending))
        elif what == "broken":  # nor then: it has forgotten
            self.carry_out(self.post(results=self.pending))
            self.pending = []
            self.later(seconds=70)
            self.run_laptop()
        elif what == "read":
            self.sync(self.now)
        elif what == "push":
            self.calendars.push()
        elif what == "pull":
            self.calendars.pull(self.now)
        elif what == "here":
            part = dice.choice(list(StepPart.objects.all()))
            with contextlib.suppress(editing.PlannerError):
                editing.place_part(part, start)
        elif what == "there" and ours:
            event = dice.choice(ours)
            event.start, event.end, event.changed = start, start + timedelta(minutes=60), self.now
        elif what == "delete" and ours:
            del self.calendars.google[dice.choice(ours).uid]
