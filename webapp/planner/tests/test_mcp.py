"""The planner's MCP tools, called like the claude.ai connector calls them."""

from typing import Any

from planner.models import Label, Revision, Series, Skip, Step, StepPart
from planner.services.scheduler import replan
from webapp.harness import McpCase

from .helpers import NOW, FrozenClockMixin, at, make_chain, make_work


def rows(text: str) -> list[list[str]]:
    """The tab-separated lines of a tool result (header first, footer lines dropped)."""
    return [line.split("\t") for line in text.splitlines() if "\t" in line]


class PlannerToolCase(FrozenClockMixin, McpCase):
    def setUp(self) -> None:
        super().setUp()
        self.work = make_work()  # Mon-Fri 09:00-18:00
        self.chain = make_chain(2, title="Reading")  # evenings 18:00-22:00, 60 min steps
        replan(NOW)
        self.first, self.second = self.chain.steps.order_by("position")
        self.grant("planner:read", "planner:write")

    def part(self, step: Step) -> StepPart:
        return StepPart.objects.get(step=step)


class AccessTests(PlannerToolCase):
    def test_an_api_token_reads_but_cannot_write(self) -> None:
        self.authorization = f"Token {self.key}"
        names = {t["name"] for t in self.rpc("tools/list").json()["result"]["tools"]}

        self.assertIn("planner_plan", names)
        self.assertIn("planner_what_if", names)  # it saves nothing, so reading is enough
        self.assertNotIn("planner_add_series", names)
        text, is_error = self.call("planner_set_done", id=f"t{self.first.pk}")
        self.assertTrue(is_error)
        self.assertIn("planner:write", text)

    def test_write_tools_say_they_write(self) -> None:
        tools = {t["name"]: t for t in self.rpc("tools/list").json()["result"]["tools"]}

        self.assertFalse(tools["planner_add_series"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["planner_undo"]["annotations"]["destructiveHint"])
        self.assertTrue(tools["planner_plan"]["annotations"]["readOnlyHint"])

    def test_bad_ids_say_what_to_use(self) -> None:
        cases: list[tuple[str, dict[str, Any], str]] = [
            ("planner_steps", {"series": "x"}, 'like "s12"'),
            ("planner_steps", {"series": "s999"}, "You have no series s999"),
            ("planner_steps", {"series": f"s{self.work.pk}"}, "not a chain"),
            ("planner_set_done", {"id": "p999"}, "You have no part p999"),
            ("planner_move_part", {"part": f"p{self.part(self.first).pk}", "start": "soon"}, '"start": Give a time'),
            ("planner_plan", {"days": 99}, "less than or equal to 31"),
        ]
        for name, arguments, message in cases:
            with self.subTest(name=name, arguments=arguments):
                text, is_error = self.call(name, **arguments)
                self.assertTrue(is_error)
                self.assertIn(message, text)


class ReadTests(PlannerToolCase):
    def test_plan_lists_events_and_chain_parts_by_start(self) -> None:
        text = self.text("planner_plan", start="2026-12-07", days=1)

        table = rows(text)
        self.assertEqual(table[0][:4], ["day", "start", "end", "min"])
        work, reading = table[1], table[2]
        self.assertEqual(
            work[:7], ["Mon", "2026-12-07 09:00", "2026-12-07 18:00", "540", f"s{self.work.pk}", "recurring", "Work"]
        )
        self.assertEqual(work[9], "2026-12-07 09:00")  # the occurrence, to move or skip it
        self.assertEqual(reading[7], f"t{self.first.pk} 1. Step 1")
        self.assertEqual(reading[8], f"p{self.part(self.first).pk} 1/1")
        self.assertIn("times: Europe/Amsterdam", text)

    def test_an_event_partly_under_a_higher_priority_is_flagged_and_keeps_its_time(self) -> None:
        Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, priority=20, start=at(12, 7, 17, 30), duration_minutes=60
        )  # below Work, above Reading
        replan(NOW)

        table = rows(self.text("planner_plan", start="2026-12-07", days=1))

        dentist = next(row for row in table if row[6] == "Dentist")
        self.assertEqual(dentist[1:3], ["2026-12-07 17:30", "2026-12-07 18:30"])
        self.assertEqual((dentist[10], dentist[11]), ("overlaps", "Overlaps with “Work”, 17:30–18:00."))
        reading = next(row for row in table if row[6] == "Reading")
        self.assertEqual(reading[1], "2026-12-07 18:30")  # the rest of the dentist stays taken

    def test_series_lists_everything_by_priority(self) -> None:
        table = rows(self.text("planner_series"))

        self.assertEqual([row[2] for row in table[1:]], ["Work", "Reading"])
        reading = table[2]
        self.assertEqual(reading[6], "0/2")
        self.assertEqual(reading[7], "2026-12-07 18:00")
        self.assertIn("18:00-22:00", reading[-1])

    def test_steps_show_each_step_and_its_parts(self) -> None:
        Step.objects.filter(pk=self.first.pk).update(description="Ak 4:387-392")
        table = rows(self.text("planner_steps", series=f"s{self.chain.pk}"))

        self.assertEqual(
            [row[0] for row in table[1:]],
            [
                f"t{self.first.pk}",
                f"p{self.part(self.first).pk}",
                f"t{self.second.pk}",
                f"p{self.part(self.second).pk}",
            ],
        )
        self.assertEqual(table[1][4], "open")
        self.assertEqual(table[2][1], "1.1")
        self.assertEqual([row[-1] for row in table], ["description", "Ak 4:387-392", "-", "-", "-"])

    def test_free_time_is_what_nothing_takes(self) -> None:
        text = self.text("planner_free_time", start="2026-12-07", days=1)

        self.assertEqual(
            [row[1:] for row in rows(text)[1:]],
            [["2026-12-07 07:00", "2026-12-07 09:00", "120"], ["2026-12-07 20:00", "2026-12-08 00:00", "240"]],
        )  # from now (07:00), around Work and the two Reading steps
        without_chains = rows(self.text("planner_free_time", start="2026-12-07", days=1, ignore_chains=True))
        self.assertEqual(without_chains[2][1:], ["2026-12-07 18:00", "2026-12-08 00:00", "360"])


class WriteTests(PlannerToolCase):
    def test_add_a_chain_with_steps_then_undo_it(self) -> None:
        mornings = Label.objects.create(name="Mornings")
        mornings.times.create(start=at(12, 7, 10), duration_minutes=120, rrule="FREQ=DAILY")
        text = self.text(
            "planner_add_series",
            title="Essay",
            kind="chain",
            priority=20,
            weekdays=["sat", "sun"],
            label=f"l{mornings.pk}",
            steps=[{"title": "Outline", "minutes": 60}, {"title": "Draft", "minutes": 90}],
        )

        essay = Series.objects.get(title="Essay")
        self.assertIn(f"Added s{essay.pk} Essay (chain)", text)
        self.assertIn("1. Outline: planned 2026-12-12 10:00-2026-12-12 11:00", text)
        self.assertIn("2. Draft: planned 2026-12-13 10:00-2026-12-13 11:30", text)
        self.assertIn("planner_undo", text)
        self.assertEqual(Revision.objects.get().label, "added Essay (by the assistant)")

        self.assertIn("added Essay", self.text("planner_undo"))
        self.assertFalse(Series.objects.filter(title="Essay").exists())

    def test_add_events(self) -> None:
        self.text("planner_add_series", title="Dentist", kind="single", start="2026-12-09 14:00", minutes=45)
        self.text(
            "planner_add_series",
            title="Gym",
            kind="recurring",
            start="2026-12-08 07:00",
            minutes=60,
            rrule="FREQ=WEEKLY;BYDAY=TU,TH",
            draining=True,
        )

        gym = Series.objects.get(title="Gym")
        self.assertEqual((gym.rrule, gym.duration_minutes, gym.draining), ("FREQ=WEEKLY;BYDAY=TU,TH", 60, True))
        self.assertEqual(Series.objects.get(title="Dentist").start, at(12, 9, 14))

    def test_a_series_that_does_not_make_sense_is_refused(self) -> None:
        attempts: list[tuple[dict[str, Any], str]] = [
            ({"kind": "single", "start": "2026-12-09 14:00"}, "Enter the event duration."),
            (
                {"kind": "recurring", "start": "2026-12-09 14:00", "minutes": 30, "rrule": "FREQ=SOMETIMES"},
                "is not valid",
            ),
            ({"kind": "chain", "weekdays": ["someday"]}, '"weekdays": Select a valid choice'),
            ({"kind": "chain", "steps": [{"title": "No length"}]}, 'Row 1: "minutes": This field is required'),
        ]
        for arguments, message in attempts:
            with self.subTest(arguments):
                text, is_error = self.call("planner_add_series", title="X", **arguments)
                self.assertTrue(is_error)
                self.assertIn(message, text)
        self.assertFalse(Series.objects.filter(title="X").exists())

    def test_a_form_error_saves_nothing(self) -> None:
        text, is_error = self.call(
            "planner_add_series", title="Spread", kind="chain", spread=True, steps=[{"title": "A", "minutes": 30}]
        )
        self.assertTrue(is_error)
        self.assertIn("Set a deadline to spread work evenly.", text)  # the page's own checks apply
        text, is_error = self.call(
            "planner_add_series",
            title="Bad",
            kind="chain",
            steps=[{"title": "A", "minutes": 30, "splittable": True, "min_part_minutes": 60}],
        )
        self.assertTrue(is_error)
        self.assertIn("step 1 was not saved", text)
        self.assertFalse(Series.objects.filter(title="Bad").exists())  # the series went with it

    def test_add_a_step_after_another(self) -> None:
        text = self.text(
            "planner_add_step", series=f"s{self.chain.pk}", after=f"t{self.first.pk}", title="Notes", minutes=30
        )

        self.assertEqual(
            list(self.chain.steps.order_by("position").values_list("title", flat=True)), ["Step 1", "Notes", "Step 2"]
        )
        self.assertIn(f"2. Notes to s{self.chain.pk} Reading: planned 2026-12-07 19:00-2026-12-07 19:30", text)
        self.assertIn("Plan updated: 1 step moved", text)  # Step 2 makes room

    def test_a_step_title_is_short_and_the_rest_goes_in_its_description(self) -> None:
        chain, long_title = f"s{self.chain.pk}", "GMM Preface (Ak 4:387-392, guide pp. 18-19)"
        text, is_error = self.call("planner_add_step", series=chain, title=long_title, minutes=30)
        self.assertTrue(is_error)
        self.assertIn("Put additional details in the description.", text)
        self.assertFalse(Step.objects.filter(title=long_title).exists())

        self.text(
            "planner_add_step", series=chain, title="GMM Preface", description="Ak 4:387-392, pp. 18-19", minutes=30
        )
        self.assertEqual(Step.objects.get(title="GMM Preface").description, "Ak 4:387-392, pp. 18-19")

    def test_a_step_named_before_the_limit_can_still_change(self) -> None:
        Step.objects.filter(pk=self.first.pk).update(title="x" * 60)

        self.text("planner_update_step", step=f"t{self.first.pk}", minutes=90)
        _, is_error = self.call("planner_update_step", step=f"t{self.first.pk}", title="y" * 41)

        self.assertTrue(is_error)
        self.first.refresh_from_db()
        self.assertEqual((self.first.title, self.first.duration_minutes), ("x" * 60, 90))

    def test_tick_off_steps_and_parts_in_order(self) -> None:
        text, is_error = self.call("planner_set_done", id=f"t{self.second.pk}")
        self.assertTrue(is_error)  # the first one comes first
        self.assertIn("Complete “Step 1” first.", text)

        self.text("planner_set_done", id=f"p{self.part(self.first).pk}")
        self.assertIsNotNone(Step.objects.get(pk=self.first.pk).done_at)
        self.text("planner_set_done", id=f"t{self.first.pk}", done=False)
        self.assertIsNone(Step.objects.get(pk=self.first.pk).done_at)
        text, is_error = self.call("planner_set_done", id=f"t{self.first.pk}", done=False)
        self.assertTrue(is_error)

    def test_finish_some_of_a_part(self) -> None:
        part = self.part(self.first)
        refused: list[tuple[dict[str, Any], str]] = [
            ({"id": f"t{self.first.pk}", "minutes": 20}, "give a part"),
            ({"id": f"p{part.pk}", "minutes": 20, "done": False}, "give a part"),
            ({"id": f"p{part.pk}", "resume": "hour"}, 'goes with "minutes"'),
            ({"id": f"p{part.pk}", "minutes": 60}, "Enter a number from 5 to 55 minutes."),
        ]
        for arguments, message in refused:
            with self.subTest(arguments=arguments):
                text, is_error = self.call("planner_set_done", **arguments)
                self.assertTrue(is_error)
                self.assertIn(message, text)

        text = self.text("planner_set_done", id=f"p{part.pk}", minutes=20, resume="tomorrow")

        self.assertIn("20 min of part", text)
        self.assertIn("the rest starts 2026-12-08", text)
        self.assertEqual(StepPart.objects.filter(step=self.first).count(), 2)

    def test_a_step_counted_in_pages(self) -> None:
        step = f"t{self.first.pk}"
        part = f"p{self.part(self.first).pk}"
        _, is_error = self.call("planner_update_step", step=step, amount=100)
        self.assertTrue(is_error)  # of what?
        self.text("planner_update_step", step=step, amount=100, unit="pages")
        refused: list[tuple[dict[str, Any], str]] = [
            ({"id": step, "amount": 20}, "give a part"),
            ({"id": part, "amount": 20, "minutes": 20}, "not both"),
            ({"id": f"p{self.part(self.second).pk}", "amount": 20}, "Complete “Step 1” first."),
        ]
        for arguments, message in refused:
            with self.subTest(arguments=arguments):
                text, is_error = self.call("planner_set_done", **arguments)
                self.assertTrue(is_error)
                self.assertIn(message, text)

        text = self.text("planner_set_done", id=part, amount=50, resume="tomorrow")

        self.assertIn("50 pages (30 min)", text)
        self.assertIn("the rest starts 2026-12-08", text)
        amounts = [row[-2] for row in rows(self.text("planner_steps", series=f"s{self.chain.pk}"))[1:4]]
        self.assertEqual(amounts, ["100 pages, 50 left", "50 pages", "-"])
        rest = StepPart.objects.get(step=self.first, done_at__isnull=True)
        self.assertIn("the step is finished", self.text("planner_set_done", id=f"p{rest.pk}", amount=50))
        self.text("planner_update_step", step=f"t{self.second.pk}", amount=9, unit="chapters")
        self.text("planner_update_step", step=f"t{self.second.pk}", amount=None, unit=None)
        self.second.refresh_from_db()
        self.assertEqual((self.second.amount, self.second.unit), (None, ""))

    def test_move_a_part_pins_it_and_unpin_lets_it_go(self) -> None:
        part = self.part(self.second)

        text = self.text("planner_move_part", part=f"p{part.pk}", start="2026-12-08 10:00", minutes=90)

        part.refresh_from_db()
        self.assertEqual((part.start, part.end, part.pinned), (at(12, 8, 10), at(12, 8, 11, 30), True))
        self.assertIn("Pinned", text)
        self.assertIn("It overlaps Work there (both stay)", text)
        self.assertIn("(Reading – 2. Step 2): planned 2026-12-07 19:00", self.text("planner_unpin", part=f"p{part.pk}"))
        self.assertFalse(StepPart.objects.get(pk=part.pk).pinned)
        text, is_error = self.call("planner_unpin", part=f"p{part.pk}")
        self.assertTrue(is_error)

    def test_move_and_skip_occurrences(self) -> None:
        self.text(
            "planner_move_occurrence",
            series=f"s{self.work.pk}",
            occurrence="2026-12-08 09:00",
            start="2026-12-08 10:00",
            minutes=480,
        )
        self.assertEqual(Skip.objects.get().moved_to, at(12, 8, 10))

        self.text(
            "planner_move_occurrence",
            series=f"s{self.work.pk}",
            occurrence="2026-12-09 09:00",
            start="2026-12-09 08:00",
            scope="following",
        )
        self.assertEqual(self.work.retimes.get().shift_minutes, -60)

        self.text("planner_skip_occurrence", series=f"s{self.work.pk}", occurrence="2026-12-11 09:00")
        self.assertIsNone(Skip.objects.get(original_start=at(12, 11, 9)).moved_to)

        cases: list[tuple[str, dict[str, Any], str]] = [
            (
                "planner_move_occurrence",
                {"series": f"s{self.chain.pk}", "occurrence": "2026-12-08 18:00", "start": "2026-12-08 19:00"},
                "planner_move_part",
            ),
            (
                "planner_move_occurrence",
                {"series": f"s{self.work.pk}", "occurrence": "2026-12-08 09:30", "start": "2026-12-08 10:00"},
                "This event is no longer scheduled at that time.",
            ),
            (
                "planner_move_occurrence",
                {
                    "series": f"s{self.work.pk}",
                    "occurrence": "2026-12-14 09:00",
                    "start": "2026-12-14 10:00",
                    "scope": "some",
                },
                '"scope": Select a valid choice',
            ),
            ("planner_skip_occurrence", {"series": f"s{self.chain.pk}", "occurrence": "2026-12-08 18:00"}, "recurring"),
        ]
        for name, arguments, message in cases:
            with self.subTest(name=name, arguments=arguments):
                text, is_error = self.call(name, **arguments)
                self.assertTrue(is_error)
                self.assertIn(message, text)

    def test_set_and_clear_a_step_deadline(self) -> None:
        Step.objects.filter(pk=self.first.pk).update(description="Chapter one")

        text = self.text("planner_update_step", step=f"t{self.first.pk}", deadline="2026-12-07 18:30")

        step = Step.objects.get(pk=self.first.pk)
        self.assertEqual(step.deadline, at(12, 7, 18, 30))
        self.assertEqual((step.title, step.description, step.duration_minutes), ("Step 1", "Chapter one", 60))
        self.assertIn("by 2026-12-07 18:30: planned 2026-12-07 18:00-2026-12-07 19:00 (late", text)
        self.assertEqual(Revision.objects.get().label, "edited Step 1 (by the assistant)")

        self.assertIn(
            "no deadline of its own", self.text("planner_update_step", step=f"t{self.first.pk}", deadline=None)
        )
        self.assertIsNone(Step.objects.get(pk=self.first.pk).deadline)

    def test_a_longer_step_pushes_the_next_one(self) -> None:
        text = self.text("planner_update_step", step=f"t{self.first.pk}", minutes=90)

        self.assertIn("Plan updated: 1 step moved", text)
        self.assertEqual(Step.objects.get(pk=self.second.pk).start, at(12, 7, 19, 30))

    def test_step_updates_that_make_no_sense_are_refused(self) -> None:
        self.text("planner_set_done", id=f"t{self.first.pk}")
        attempts: list[tuple[dict[str, Any], str]] = [
            ({"step": f"t{self.second.pk}"}, "at least one field"),
            ({"step": f"t{self.first.pk}", "minutes": 30}, "is finished"),
            ({"step": f"t{self.second.pk}", "splittable": True, "min_part_minutes": 90}, "was not saved"),
            ({"step": f"t{self.second.pk}", "deadline": "Friday"}, '"deadline": Give a time'),
        ]
        for arguments, message in attempts:
            with self.subTest(arguments):
                text, is_error = self.call("planner_update_step", **arguments)
                self.assertTrue(is_error)
                self.assertIn(message, text)
        self.text("planner_update_step", step=f"t{self.first.pk}", title="Read chapter 1")  # a name can change
        self.assertEqual(Step.objects.get(pk=self.first.pk).title, "Read chapter 1")

    def test_update_a_chain_and_an_event(self) -> None:
        Series.objects.filter(pk=self.chain.pk).update(color="#123456")

        text = self.text("planner_update_series", series=f"s{self.chain.pk}", deadline="2026-12-07 19:30", priority=60)

        chain = Series.objects.get(pk=self.chain.pk)
        self.assertEqual((chain.deadline, chain.priority, chain.color), (at(12, 7, 19, 30), 60, "#123456"))
        self.assertEqual((chain.label, chain.allowed_weekdays), (self.chain.label, "0123456"))
        self.assertIn("Changed deadline, priority of s", text)
        self.text("planner_update_series", series=f"s{self.chain.pk}", deadline=None)
        self.assertIsNone(Series.objects.get(pk=self.chain.pk).deadline)

        self.text("planner_update_series", series=f"s{self.work.pk}", minutes=480, until="2026-12-31 09:00")
        work = Series.objects.get(pk=self.work.pk)
        self.assertEqual((work.duration_minutes, work.until, work.rrule), (480, at(12, 31, 9), self.work.rrule))

    def test_series_updates_that_make_no_sense_are_refused(self) -> None:
        attempts: list[tuple[dict[str, Any], str]] = [
            ({"series": f"s{self.chain.pk}"}, "at least one field"),
            ({"series": f"s{self.chain.pk}", "kind": "single"}, '"kind" cannot be changed'),
            ({"series": f"s{self.chain.pk}", "steps": []}, '"steps" cannot be changed'),
            ({"series": f"s{self.chain.pk}", "spread": True}, "Set a deadline to spread work evenly."),
            ({"series": f"s{self.work.pk}", "rrule": None}, "Enter a recurrence rule or select another repeat option."),
        ]
        for arguments, message in attempts:
            with self.subTest(arguments):
                text, is_error = self.call("planner_update_series", **arguments)
                self.assertTrue(is_error)
                self.assertIn(message, text)

    def test_undo_with_nothing_to_undo(self) -> None:
        text, is_error = self.call("planner_undo")

        self.assertTrue(is_error)
        self.assertIn("Nothing to undo", text)


class WhatIfTests(PlannerToolCase):
    def test_adding_a_higher_priority_event_shows_what_moves_and_saves_nothing(self) -> None:
        text = self.text(
            "planner_what_if",
            add=[{"title": "Concert", "kind": "single", "priority": 90, "start": "2026-12-07 18:00", "minutes": 120}],
        )

        self.assertIn("Nothing was saved.", text)
        self.assertIn("new: Concert (single)\n  2026-12-07 18:00-2026-12-07 20:00", text)
        self.assertIn(
            "Reading – 1. Step 1: 2026-12-07 18:00-2026-12-07 19:00 -> 2026-12-07 20:00-2026-12-07 21:00", text
        )
        self.assertFalse(Series.objects.filter(title="Concert").exists())
        self.assertFalse(Revision.objects.exists())

    def test_an_event_that_would_overlap_a_new_one_is_reported(self) -> None:
        text = self.text(
            "planner_what_if",
            add=[{"title": "Lunch", "kind": "single", "priority": 90, "start": "2026-12-07 17:00", "minutes": 90}],
        )

        self.assertIn("  Work 2026-12-07 09:00: Overlaps with “Lunch”, 17:00–18:00.", text)

    def test_a_new_chain_and_a_removed_series(self) -> None:
        text = self.text(
            "planner_what_if",
            add=[
                {
                    "title": "Course",
                    "kind": "chain",
                    "priority": 1,
                    "deadline": "2026-12-07 20:00",
                    "depends_on": [f"s{self.chain.pk}"],
                    "steps": [{"title": "Lesson", "minutes": 60}],
                }
            ],
            remove=[f"s{self.work.pk}"],
        )

        self.assertIn("Course – 1. Lesson: 2026-12-07 20:00-2026-12-07 21:00 late", text)  # after Reading
        self.assertIn("late before: 0, after: 1", text)

    def test_it_needs_something_to_try(self) -> None:
        attempts: list[tuple[dict[str, Any], str]] = [
            ({}, 'Give "add"'),
            ({"add": ["Concert"]}, '"add": Give a list of objects'),
            ({"remove": ["s999"]}, "There is no series s999"),
            ({"add": [{"title": "X", "kind": "single"}]}, "Enter the event start date."),
        ]
        for arguments, message in attempts:
            with self.subTest(arguments):
                text, is_error = self.call("planner_what_if", **arguments)
                self.assertTrue(is_error)
                self.assertIn(message, text)

    def test_what_would_be_refused_is_refused_here_too(self) -> None:
        """A draft goes through the same form as a series that is saved."""
        attempts: list[tuple[dict[str, Any], str]] = [
            ({"title": "X", "kind": "chain", "spread": True}, "Set a deadline to spread work evenly."),
            ({"title": "X", "kind": "chain", "depends_on": [f"s{self.work.pk}"]}, "depends_on"),
            (
                {
                    "title": "X",
                    "kind": "single",
                    "start": "2026-12-08",
                    "minutes": 30,
                    "steps": [{"title": "A", "minutes": 30}],
                },
                "Only a chain has steps",
            ),
            ({"title": "X", "kind": "chain", "steps": ["A"]}, '"steps": Give a list of objects'),
        ]
        for item, message in attempts:
            with self.subTest(item):
                text, is_error = self.call("planner_what_if", add=[item])
                self.assertTrue(is_error)
                self.assertIn(message, text)


class UpdateTests(PlannerToolCase):
    def test_what_isnt_given_stays_as_it_was(self) -> None:
        other = make_chain(1, title="First")
        Series.objects.filter(pk=self.chain.pk).update(
            description="Novels", not_before=at(12, 7, 8), deadline=at(12, 20, 22), spread=True, allowed_weekdays="024"
        )
        self.chain.depends_on.add(other)
        before = Series.objects.filter(pk=self.chain.pk).values().get()

        self.text("planner_update_series", series=f"s{self.chain.pk}", title="Reading more")

        after = Series.objects.filter(pk=self.chain.pk).values().get()
        self.assertEqual({**before, "title": "Reading more", "updated_at": after["updated_at"]}, after)
        self.assertEqual(list(self.chain.depends_on.all()), [other])

    def test_a_moved_single_event_keeps_its_move_when_only_its_title_changes(self) -> None:
        dentist = Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, start=at(12, 9, 14), duration_minutes=45
        )
        Skip.objects.create(series=dentist, original_start=at(12, 9, 14), moved_to=at(12, 9, 16))

        self.text("planner_update_series", series=f"s{dentist.pk}", title="Dentist, at last")

        self.assertEqual(dentist.skips.get().moved_to, at(12, 9, 16))
