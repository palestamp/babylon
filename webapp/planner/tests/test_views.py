import re
from datetime import date, time, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from planner.models import Series, Skip, Step, StepPart
from planner.services import config, editing, scheduler
from planner.services.scheduler import replan

from .dialogs import dialogs, step_panels, week_steps
from .helpers import PRESET, FrozenClockMixin, at, make_chain, make_work


class PlannerViewTests(TestCase):
    def setUp(self) -> None:
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def get(self, name: str, *args: Any) -> Any:  # the test client response, which also carries `context`
        return self.client.get(reverse(name, args=args), HTTP_HOST="127.0.0.1")

    def test_empty_series_list(self) -> None:
        self.assertContains(self.get("planner:series_list"), "No projects yet")

    def test_series_list_links_each_series_and_shows_when_it_is_next(self) -> None:
        tomorrow = timezone.now() + timedelta(days=1)
        dentist = Series.objects.create(title="Dentist", kind=Series.Kind.SINGLE, start=tomorrow, duration_minutes=30)
        chain = make_chain(2, title="Driving theory", opens=None, closes=None)
        replan()

        response = self.get("planner:series_list")

        self.assertContains(response, reverse("planner:series_detail", args=[dentist.pk]))
        self.assertContains(response, reverse("planner:series_detail", args=[chain.pk]))
        rows = {row["series"].pk: row for row in response.context["overview"]}
        self.assertEqual(rows[dentist.pk]["next"], tomorrow)
        self.assertIsNotNone(rows[chain.pk]["next"])
        self.assertNotContains(response, "planner-item")  # no day-by-day list: that is the week page

    def test_a_series_with_nothing_coming_shows_a_dash(self) -> None:
        past = timezone.now() - timedelta(days=3)
        old = make_work(title="Old", start=past, rrule="FREQ=DAILY", until=past + timedelta(days=1))

        response = self.get("planner:series_list")

        self.assertIsNone(response.context["overview"][0]["next"])
        self.assertContains(response, '<td class="plan-next">–</td>', html=True)
        self.assertContains(response, old.title)

    def test_single_events_that_are_over_are_not_listed(self) -> None:
        now = timezone.now()

        def single(title: str, start: timedelta, moved: timedelta | None = None, minutes: int | None = None) -> None:
            series = Series.objects.create(title=title, kind=Series.Kind.SINGLE, start=now + start, duration_minutes=60)
            if moved is not None:
                Skip.objects.create(
                    series=series, original_start=now + start, moved_to=now + moved, duration_minutes=minutes
                )

        day, hour = timedelta(days=1), timedelta(hours=1)
        single("Over", -2 * hour)
        single("Moved back and over", day, moved=-day)
        single("Going on", -hour / 2)
        single("Still going, made longer", -2 * hour, moved=-2 * hour, minutes=180)
        single("Moved to tomorrow", -day, moved=day)
        single("Beyond the plan", 3000 * day)

        response = self.get("planner:series_list")

        self.assertEqual(
            {row["series"].title for row in response.context["overview"]},
            {"Going on", "Still going, made longer", "Moved to tomorrow", "Beyond the plan"},
        )
        self.assertContains(response, "2 past events are available in")
        self.assertEqual(Series.objects.count(), 6)  # only hidden: the week still shows them

    def test_a_recurring_series_shows_its_next_occurrence(self) -> None:
        work = make_work(start=timezone.now() - timedelta(days=3), rrule="FREQ=DAILY")

        row = self.get("planner:series_list").context["overview"][0]

        self.assertEqual(row["series"].pk, work.pk)
        self.assertIsNotNone(row["next"])

    def test_series_list_flags_unplaceable_steps(self) -> None:
        chain = make_chain(1, allowed_weekdays="0123456")
        Step.objects.filter(series=chain).update(duration_minutes=24 * 60 * 2)  # longer than any window

        response = self.get("planner:series_list")

        self.assertContains(response, "Unscheduled")
        self.assertContains(
            response, '<summary class="chip-late">Unscheduled</summary>Step 1: This step is longer than'
        )

    def test_a_series_without_trouble_has_no_status(self) -> None:
        make_chain(1)
        replan()

        response = self.get("planner:series_list")

        self.assertNotContains(response, "chip-late")

    def test_chain_page_lists_steps_in_order(self) -> None:
        chain = make_chain(3)
        Step.objects.filter(series=chain, position=1).update(done_at=timezone.now())
        Step.objects.filter(series=chain, position=2).update(pinned_not_before=timezone.now() + timedelta(days=30))
        replan()

        response = self.get("planner:series_detail", chain.pk)

        self.assertEqual([row["step"].position for row in response.context["rows"]], [1, 2, 3])
        self.assertContains(response, "Completed ")

    def taken_back(self, panel: dict[str, Any]) -> bool:
        return bool(panel["reopen"]) or any("reopen" in entry for entry in panel["completed"])

    def test_chain_page_is_one_closed_line_per_step(self) -> None:
        chain = make_chain(4)
        Step.objects.filter(series=chain, position__lte=2).update(done_at=timezone.now(), deadline=timezone.now())
        replan()

        page = self.get("planner:series_detail", chain.pk).content.decode()

        working, finished = page.split('<section class="steps-finished">')  # the finished steps are below the others
        self.assertEqual([part.count('<details class="step-more"') for part in (working, finished)], [2, 2])
        steps = [step for part in (finished, working) for step in part.split('<details class="step-more"')[1:]]
        self.assertFalse([step for step in steps if re.search(r"\sopen$", step.split(">")[0])])
        lines = [step.split("</summary>")[0] for step in steps]
        for line in lines:
            self.assertNotIn("<button", line)
        for line in lines[:2]:  # a finished step only says when
            self.assertEqual(line.count('class="step-fact"'), 1)
            self.assertIn("Completed ", line)
            self.assertNotIn("chip-late", line)
        # one thing to finish (the current step), one to take back (the latest finished one)
        panels = step_panels(page)
        self.assertEqual([panel["finish"] is not None for panel in panels], [False, False, True, False])
        self.assertEqual([self.taken_back(panel) for panel in panels], [False, True, False, False])
        header = page.split('class="series-head"')[1].split("</header>")[0]
        self.assertNotIn("Chain", header)
        self.assertNotIn("priority", header)
        for gone in ("Set exact time", "Change time", "Schedule automatically"):  # those are in the week
            self.assertNotIn(gone, page)
        self.assertIn('id="step-add"', header)

    def test_only_a_project_offers_a_new_step(self) -> None:
        self.assertContains(self.get("planner:series_detail", make_chain(0).pk), 'id="step-add"')
        self.assertNotContains(self.get("planner:series_detail", make_work().pk), 'id="step-')

    def test_chain_page_without_steps(self) -> None:
        chain = make_chain(0)

        self.assertContains(self.get("planner:series_detail", chain.pk), "Add a step to start planning this project.")

    def test_recurring_page_lists_upcoming_occurrences(self) -> None:
        work = make_work(start=timezone.now() - timedelta(days=3), rrule="FREQ=DAILY")

        response = self.get("planner:series_detail", work.pk)

        self.assertEqual(len(response.context["occurrences"]), 10)

    def test_ended_series_has_no_upcoming(self) -> None:
        past = timezone.now() - timedelta(days=3)
        series = Series.objects.create(title="Old", kind=Series.Kind.SINGLE, start=past, duration_minutes=30)

        self.assertContains(self.get("planner:series_detail", series.pk), "No upcoming dates")

    def test_unknown_series_is_404(self) -> None:
        self.assertEqual(self.get("planner:series_detail", 999).status_code, 404)

    def test_login_required(self) -> None:
        self.client.logout()

        for name in ("series_list", "week", "year", "settings"):
            with self.subTest(name):
                response = self.get(f"planner:{name}")
                self.assertEqual(response.status_code, 302)
                self.assertIn("/accounts/login/", response["Location"])

    def test_nav_tab_is_active(self) -> None:
        self.assertContains(self.get("planner:series_list"), 'nav-link active" href="/planner/series/"')
        self.assertContains(self.get("planner:week"), 'nav-link active" href="/planner/"')
        self.assertContains(self.get("planner:year"), 'nav-link active" href="/planner/year/"')


class PlannerPageActionTests(FrozenClockMixin, TestCase):
    """The forms and buttons on the pages."""

    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def post(self, name: str, *args: Any, follow: bool = False, **data: Any) -> Any:
        return self.client.post(reverse(name, args=args), data, follow=follow)

    def test_new_series_form_and_create(self) -> None:
        page = self.client.get(reverse("planner:series_new"))
        self.assertContains(page, ':value="kind"')
        self.assertContains(page, "repeat-choice")

        response = self.post(
            "planner:series_new",
            title="Driving theory",
            kind="chain",
            priority="10",
            color=PRESET,
            weekdays=["0", "2"],
        )

        series = Series.objects.get()
        self.assertRedirects(response, reverse("planner:series_detail", args=[series.pk]))
        self.assertEqual((series.kind, series.allowed_weekdays), ("chain", "02"))

    def test_invalid_series_shows_errors(self) -> None:
        response = self.post("planner:series_new", title="", kind="single", priority="1", color=PRESET)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter a title.")
        self.assertFalse(Series.objects.exists())

    def test_edit_series(self) -> None:
        series = make_work()

        page = self.client.get(reverse("planner:series_edit", args=[series.pk]))
        self.assertContains(page, "Edit event</h3>")
        self.assertContains(page, "&larr; Work</a>")
        response = self.client.post(
            reverse("planner:series_edit", args=[series.pk]),
            {
                "title": "Job",
                "kind": "recurring",
                "priority": "60",
                "color": PRESET,
                "time-first-start_0": "2026-12-07",
                "time-first-start_1": "09:00",
                "time-first-duration_minutes": "540",
                "time-first-rrule": "FREQ=DAILY",
            },
        )

        self.assertRedirects(response, reverse("planner:series_detail", args=[series.pk]))
        series.refresh_from_db()
        self.assertEqual((series.title, series.priority, series.rrule), ("Job", 50, "FREQ=DAILY"))

    def test_delete_series_redirects_htmx_to_the_agenda(self) -> None:
        series = make_work()

        response = self.post("planner:series_delete", series.pk)

        self.assertEqual(response["HX-Redirect"], reverse("planner:series_list"))
        self.assertFalse(Series.objects.exists())

    def test_add_step_and_reject_an_empty_one(self) -> None:
        chain = make_chain(0)

        self.post("planner:step_add", chain.pk, title="First", description="read ch. 1", duration_minutes="45")
        response = self.post("planner:step_add", chain.pk, title="", duration_minutes="45", follow=True)

        step = chain.steps.get()
        self.assertEqual((step.position, step.description, step.duration_minutes), (1, "read ch. 1", 45))
        self.assertIsNotNone(step.start)
        self.assertContains(response, "Enter a title and duration for this step.")

    def test_a_long_step_title_is_refused_with_the_reason(self) -> None:
        chain = make_chain(steps=1)
        response = self.post("planner:step_add", chain.pk, title="x" * 41, duration_minutes="45", follow=True)
        self.assertContains(response, "Use up to 40 characters.")
        self.assertFalse(chain.steps.filter(title="x" * 41).exists())

    def test_the_step_form_knows_how_long_blocks_may_be(self) -> None:
        chain = make_chain(2)
        replan()
        first, second = chain.steps.order_by("position")
        part = first.parts.get()
        part.done_at, first.done_at = timezone.now(), timezone.now()
        part.save()
        first.save()
        config.save({"max_block_minutes": 45})

        sizes = [
            self.client.get(reverse("planner:step_edit", args=[step.pk])).context["sizes"] for step in (first, second)
        ]
        worked = int((part.end - part.start).total_seconds() // 60)
        self.assertEqual(sizes[0], {"max": 45, "min": 30, "held": worked, "done": True})
        self.assertEqual(sizes[1], {"max": 45, "min": 30, "held": 0, "done": False})
        page = self.client.get(reverse("planner:series_detail", args=[chain.pk]))
        self.assertEqual(page.context["sizes"], sizes[1])

    def test_what_is_wrong_with_a_new_steps_dates_is_said_in_its_dialog(self) -> None:
        chain = make_chain(0)
        step = {"title": "Kant", "duration_minutes": "45", "not_before_0": "2099-01-05"}
        url = reverse("planner:step_add", args=[chain.pk])

        refused = self.client.post(url, {**step, "deadline_1": "10:00"}, headers={"X-Planner-Editor": "1"})
        self.assertEqual((refused.status_code, refused.json()), (422, {"": "Enter a date as well."}))

        self.client.post(url, {**step, "deadline_0": "2099-01-07"}, headers={"X-Planner-Editor": "1"})
        added = chain.steps.get()
        self.assertEqual(timezone.localtime(added.not_before).date(), date(2099, 1, 5))
        self.assertIsNotNone(added.deadline)

    def test_steps_cannot_be_added_to_an_event(self) -> None:
        response = self.post("planner:step_add", make_work().pk, title="x", duration_minutes="5", follow=True)

        self.assertContains(response, "Steps can only be added to projects.")

    def test_done_in_order_and_reopen(self) -> None:
        chain = make_chain(2)
        first, second = chain.steps.order_by("position")

        refused = self.post("planner:step_done", second.pk, done="1", follow=True)
        self.post("planner:step_done", first.pk, done="1")
        first.refresh_from_db()
        self.post("planner:step_done", first.pk, done="0")

        self.assertContains(refused, "Complete “Step 1” first.")
        self.assertIsNotNone(first.done_at)
        first.refresh_from_db()
        self.assertIsNone(first.done_at)

    def test_move_and_clear(self) -> None:
        chain = make_chain(2)
        step = chain.steps.first()
        assert step is not None

        target = timezone.localtime() + timedelta(days=30)
        self.post("planner:step_move", step.pk, when_0=target.strftime("%Y-%m-%d"), when_1=target.strftime("%H:%M"))
        step.refresh_from_db()
        moved = step.start
        assert step.start is not None
        week = self.client.get(reverse("planner:week"), {"start": timezone.localdate(step.start).isoformat()})
        self.post("planner:step_about", step.pk, start_0="", start_1="", deadline_0="", deadline_1="")
        step.refresh_from_db()

        assert moved is not None and step.start is not None
        self.assertGreaterEqual(moved, target.replace(second=0, microsecond=0))
        shown = [
            s["window"].get("start", {}).get("at") for s in week_steps(week.content.decode()) if s["pk"] == step.pk
        ]
        self.assertEqual(shown, [target.strftime("%Y-%m-%dT%H:%M")])
        self.assertEqual((step.not_before, step.pinned_not_before), (None, None))
        self.assertLess(step.start, moved)

    def test_move_needs_a_valid_time(self) -> None:
        step = make_chain(1).steps.get()

        empty = self.post("planner:step_move", step.pk, when_0="", when_1="", follow=True)
        bad = self.post("planner:step_move", step.pk, when_0="tomorrow-ish", when_1="", follow=True)

        self.assertContains(empty, "Enter a date and a start time.")
        self.assertContains(bad, "Enter a date and a start time.")

    def test_a_finished_step_cannot_be_moved(self) -> None:
        step = make_chain(1).steps.get()
        step.done_at = timezone.now()
        step.save()

        response = self.post("planner:step_move", step.pk, when_0="2099-01-05", when_1="12:00", follow=True)

        self.assertContains(response, "The dates of a completed step can&#x27;t be changed.")

    def test_edit_and_delete_a_step(self) -> None:
        chain = make_chain(2)
        first, second = chain.steps.order_by("position")

        self.assertContains(self.client.get(reverse("planner:step_edit", args=[first.pk])), "Step 1")
        self.post("planner:step_edit", first.pk, title="Renamed", description="", duration_minutes="30")
        response = self.post("planner:step_delete", second.pk)

        first.refresh_from_db()
        self.assertEqual((first.title, first.duration_minutes), ("Renamed", 30))
        self.assertEqual(response["HX-Redirect"], reverse("planner:series_detail", args=[chain.pk]))
        self.assertEqual(chain.steps.count(), 1)

    def test_skip_and_restore_an_occurrence(self) -> None:
        work = make_work(start=timezone.now() + timedelta(days=1), rrule="FREQ=DAILY")
        page = self.client.get(reverse("planner:series_detail", args=[work.pk]))
        start = page.context["occurrences"][0][0].start.isoformat()

        self.post("planner:occurrence_skip", work.pk, start=start)
        skipped = self.client.get(reverse("planner:series_edit", args=[work.pk]))
        self.post("planner:occurrence_restore", Skip.objects.get().pk)

        self.assertEqual(len(skipped.context["times"][0].skips), 1)
        self.assertContains(skipped, "restore")
        self.assertFalse(Skip.objects.exists())

    def test_move_one_occurrence_from_the_series_page(self) -> None:
        work = make_work()
        start = at(12, 8, 9).isoformat()

        bad = self.post("planner:place", id=work.pk, start=start, when_0="", follow=True)
        self.post("planner:place", id=work.pk, start=start, when_0="2026-12-11", when_1="10:00")
        page = self.client.get(reverse("planner:series_detail", args=[work.pk]))

        self.assertContains(bad, "Enter a date and a start time.")
        self.assertEqual(Skip.objects.get().moved_to, at(12, 11, 10))
        self.assertContains(page, "Originally scheduled for Tuesday at 09:00.")
        self.assertContains(page, ">Restore original time<")
        self.post("planner:occurrence_restore", Skip.objects.get().pk)
        self.assertFalse(Skip.objects.exists())

    def test_skipping_nonsense_is_refused(self) -> None:
        work = make_work()

        garbage = self.post("planner:occurrence_skip", work.pk, start="soon", follow=True)
        naive = self.post("planner:occurrence_skip", work.pk, start="2026-12-08T09:00:00", follow=True)
        missing = self.post("planner:occurrence_skip", work.pk, start="2026-12-08T10:00:00+01:00", follow=True)

        for response in (garbage, naive, missing):
            self.assertContains(response, "This event is no longer scheduled at that time.")
        self.assertFalse(Skip.objects.exists())

    def test_an_id_that_is_no_number_is_not_found(self) -> None:
        posts: list[tuple[str, dict[str, str]]] = [
            ("planner:place", {"kind": "occurrence", "minutes": "30"}),
            ("planner:place", {"kind": "part", "id": "x", "minutes": "30"}),
            ("planner:priorities", {"series": "x", "join": "0"}),
        ]
        for name, data in posts:
            with self.subTest(name=name, data=data):
                self.assertEqual(self.client.post(reverse(name), data).status_code, 404)

    def test_a_moved_part_is_pinned_and_can_be_unpinned(self) -> None:
        chain = make_chain(2)
        first, second = chain.steps.order_by("position")
        replan()
        part = first.parts.get()
        local = timezone.localtime(part.start)

        self.post("planner:place", kind="part", id=part.pk, when_0=f"{local:%Y-%m-%d}", when_1=f"{local:%H:%M}")
        page = self.client.get(reverse("planner:week"), {"start": f"{local:%Y-%m-%d}"})
        self.assertTrue(first.parts.get().pinned)
        offered = [step for step in week_steps(page.content.decode()) if "unpin" in step["planned"]]
        self.assertEqual(len(offered), 1)  # only the pinned part offers it

        self.post("planner:part_unpin", part.pk)
        self.assertFalse(first.parts.get().pinned)

    def test_the_week_page_follows_what_moved_to_another_week(self) -> None:
        chain = make_chain(1)
        replan()
        part = chain.steps.get().parts.get()
        week = reverse("planner:week")
        here = f"{week}?start=2030-01-07"

        for day, start, end, page, expected in (
            ("2030-01-09", "10:00", "11:00", here, here),  # the same week
            ("2030-01-15", "10:00", "11:00", here, f"{week}?start=2030-01-14"),
            ("2030-01-02", "10:00", "11:00", here, f"{week}?start=2029-12-31"),
            ("2030-01-06", "23:30", "00:30", here, here),  # runs on into the week shown
            ("2030-01-16", "10:00", "11:00", "/planner/series/", "/planner/series/"),  # another page: stay
            ("2030-01-17", "10:00", "", here, here),  # refused: stay
        ):
            with self.subTest(day=day, page=page):
                data = {"kind": "part", "id": part.pk, "when_0": day, "when_1": start, "end": end, "next": page}
                response = self.client.post(reverse("planner:place"), data)
                self.assertRedirects(response, expected, fetch_redirect_response=False)

    def test_set_time_form_and_view(self) -> None:
        chain = make_chain(1)
        step = chain.steps.get()
        replan()
        part = step.parts.get()

        day = timezone.localdate(part.start).isoformat()
        page = self.client.get(reverse("planner:week"), {"start": day})
        bad = self.post("planner:place", kind="part", id=part.pk, when_0="", follow=True)
        self.post("planner:place", kind="part", id=part.pk, when_0="2030-01-07", when_1="17:30")

        self.assertTrue(any("move" in panel for panel in dialogs(page.content.decode()).values()))
        self.assertContains(bad, "Enter a date and a start time.")
        part.refresh_from_db()
        self.assertTrue(part.pinned)
        self.assertEqual(timezone.localtime(part.start).strftime("%Y-%m-%d %H:%M"), "2030-01-07 17:30")

    def test_actions_only_accept_post(self) -> None:
        chain = make_chain(1)
        step = chain.steps.get()

        for name, pk in [
            ("step_done", step.pk),
            ("part_unpin", 1),
            ("step_move", step.pk),
            ("series_delete", chain.pk),
        ]:
            with self.subTest(name):
                self.assertEqual(self.client.get(reverse(f"planner:{name}", args=[pk])).status_code, 405)
        self.assertEqual(self.client.get(reverse("planner:place")).status_code, 405)

    def test_series_list_links_to_the_form_and_shows_progress(self) -> None:
        chain = make_chain(2)
        step = chain.steps.first()
        assert step is not None
        step.done_at = timezone.now()
        step.save()

        response = self.client.get(reverse("planner:series_list"))

        self.assertContains(response, reverse("planner:series_new"))
        self.assertContains(response, '<td class="plan-done">1 of 2</td>')


class SplitStepPageTests(FrozenClockMixin, TestCase):
    """A step that is cut into parts on the pages."""

    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        # an hour a day at 19:00: a two-hour step needs two days
        self.chain = make_chain(0, opens=time(19), closes=time(20))
        self.step = Step.objects.create(series=self.chain, position=1, title="Practice", duration_minutes=120)
        Step.objects.filter(pk=self.step.pk).update(splittable=True)
        replan()

    def test_the_week_numbers_the_parts(self) -> None:
        response = self.client.get(reverse("planner:week"))

        self.assertContains(response, "Practice · Block 1 of 2")
        self.assertContains(response, "Practice · Block 2 of 2")
        steps = [panel["step"] for panel in dialogs(response.content.decode()).values() if "step" in panel]
        self.assertEqual(sorted((step["part"], step["parts"]) for step in steps), [(1, 2), (2, 2)])

    def test_the_series_page_finishes_and_reopens_parts_in_order(self) -> None:
        first, second = (reverse("planner:part_done", args=[p.pk]) for p in self.step.parts.order_by("index"))
        series = reverse("planner:series_detail", args=[self.chain.pk])

        before = self.client.get(series)
        self.client.post(first, {"done": "1"})
        after = self.client.get(series).content.decode()

        (panel,) = step_panels(before.content.decode())
        self.assertEqual((panel["finish"]["url"], panel["finish"]["label"]), (first, "Complete block"))
        self.assertEqual(panel["completed"], [])
        (panel,) = step_panels(after)
        self.assertEqual((panel["finish"]["url"], panel["finish"]["label"]), (second, "Complete step"))
        self.assertEqual([e["reopen"] for e in panel["completed"]], [{"url": first, "label": "Reopen block 1"}])

    def test_finishing_parts_through_the_page(self) -> None:
        first, second = self.step.parts.order_by("index")

        refused = self.client.post(reverse("planner:part_done", args=[second.pk]), {"done": "1"}, follow=True)
        self.client.post(reverse("planner:part_done", args=[first.pk]), {"done": "1"})
        self.client.post(reverse("planner:part_done", args=[first.pk]), {"done": "0"})

        self.assertContains(refused, "Complete block 1 first.")
        first.refresh_from_db()
        self.assertIsNone(first.done_at)

    def test_finishing_some_of_a_part_through_the_page(self) -> None:
        first, second = self.step.parts.order_by("index")
        url = reverse("planner:part_partly_done", args=[first.pk])

        page = self.client.get(reverse("planner:week"), {"start": timezone.localdate(first.start).isoformat()})
        self.assertContains(page, url)
        self.assertNotContains(page, reverse("planner:part_partly_done", args=[second.pk]))

        wrong = self.client.post(url, {"minutes": "half", "resume": "hour"}, follow=True)
        self.assertContains(wrong, "Enter the number of minutes worked.")

        done = self.client.post(url, {"minutes": "20", "resume": "tomorrow"}, follow=True)
        self.assertContains(done, "20 minutes completed · Work resumes")
        first.refresh_from_db()
        self.assertEqual((first.done_at is not None, first.length), (True, timedelta(minutes=20)))
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_finishing_some_pages_through_the_page(self) -> None:
        Step.objects.filter(pk=self.step.pk).update(amount=100, unit="pages")
        first = self.step.parts.order_by("index")[0]
        url = reverse("planner:part_partly_done", args=[first.pk])

        page = self.client.get(reverse("planner:week"), {"start": timezone.localdate(first.start).isoformat()})
        offered = [step["finish"]["log"] for step in week_steps(page.content.decode()) if "finish" in step]
        self.assertEqual([(log["unit"], log["before"], log["total"]) for log in offered], [("pages", 0, 100)])

        wrong = self.client.post(url, {"reached": "some", "resume": "hour"}, follow=True)
        self.assertContains(wrong, "Enter the total as a whole number.")
        done = self.client.post(url, {"reached": "25", "resume": "tomorrow"}, follow=True)
        self.assertContains(done, "Progress saved. · 25 of 100 pages completed · Work resumes")
        chain = self.client.get(reverse("planner:series_detail", args=[self.chain.pk]))
        (panel,) = step_panels(chain.content.decode())
        self.assertEqual(panel["progress"]["done"], "25 of 100 pages completed")

        rest = self.step.parts.filter(done_at__isnull=True).order_by("index")[0]
        page = self.client.get(reverse("planner:week"), {"start": timezone.localdate(rest.start).isoformat()})
        offered = [step["finish"]["log"] for step in week_steps(page.content.decode()) if "finish" in step]
        self.assertEqual([(log["unit"], log["before"], log["total"]) for log in offered], [("pages", 25, 100)])
        url = reverse("planner:part_partly_done", args=[rest.pk])
        behind = self.client.post(url, {"reached": "25", "resume": "tomorrow"}, follow=True)
        self.assertContains(behind, "Enter a total from 26 to 100.")
        done = self.client.post(url, {"reached": "100", "resume": "tomorrow"}, follow=True)
        self.assertContains(done, "100 of 100 pages completed · Step completed")
        self.step.refresh_from_db()
        self.assertIsNotNone(self.step.done_at)

    def test_adding_a_step_counted_in_pages(self) -> None:
        url = reverse("planner:step_add", args=[self.chain.pk])
        data = {"title": "Kant", "duration_minutes": "60", "amount": "100"}

        self.assertContains(self.client.post(url, data, follow=True), "Enter a unit, such as pages or exercises.")
        self.client.post(url, {**data, "unit": "pages"})

        step = Step.objects.get(title="Kant")
        self.assertEqual((step.amount, step.unit), (100, "pages"))

    def test_a_wait_is_the_earliest_start_both_pages_show_until_cleared(self) -> None:
        wait = timezone.now() + timedelta(hours=1)
        series = reverse("planner:series_detail", args=[self.chain.pk])
        for when, shown in [(wait, True), (timezone.now() - timedelta(hours=1), False)]:
            Step.objects.filter(pk=self.step.pk).update(pinned_not_before=when)
            start = timezone.localdate(scheduler.current()[1].placements[self.step.pk].start)
            week = reverse("planner:week") + f"?start={start.isoformat()}"
            with self.subTest(shown=shown):
                steps = week_steps(self.client.get(week).content.decode())
                steps += step_panels(self.client.get(series).content.decode())
                self.assertEqual(["start" in step["window"] for step in steps], [shown] * len(steps))

        Step.objects.filter(pk=self.step.pk).update(pinned_not_before=wait)
        back = self.client.post(reverse("planner:step_about", args=[self.step.pk]), {"start_0": "", "next": series})

        self.assertRedirects(back, series)
        self.step.refresh_from_db()
        self.assertIsNone(self.step.pinned_not_before)

    def test_the_week_offers_to_move_the_whole_step(self) -> None:
        move = reverse("planner:step_move", args=[self.step.pk])
        page = self.client.get(reverse("planner:week"))
        self.assertContains(page, f'data-step-move="{move}"', count=2)

        first = self.step.parts.order_by("index").first()
        assert first is not None
        editing.set_part_done(first, done=True)

        self.assertNotContains(self.client.get(reverse("planner:week")), "data-step-move")  # one part left: no question

    def test_moving_the_whole_step_leaves_nothing_before_and_the_week_follows(self) -> None:
        first = self.step.parts.order_by("index").first()
        assert first is not None
        # its pin is released (earlier than where the step goes)
        editing.place_part(first, first.start + timedelta(days=2))
        week = reverse("planner:week")
        target = timezone.localtime() + timedelta(days=14)
        values = {
            "when_0": target.strftime("%Y-%m-%d"),
            "when_1": "19:00",
            "kind": "part",
            "id": first.pk,
            "next": week,
        }

        response = self.client.post(reverse("planner:step_move", args=[self.step.pk]), values)

        parts = list(self.step.parts.order_by("index"))
        wait = Step.objects.get(pk=self.step.pk).not_before
        assert wait is not None
        self.assertEqual(timezone.localtime(wait).strftime("%Y-%m-%d %H:%M"), f"{target:%Y-%m-%d} 19:00")
        self.assertTrue(all(part.start >= wait and not part.pinned for part in parts))
        monday = timezone.localdate(parts[0].start)
        self.assertRedirects(response, f"{week}?start={monday - timedelta(days=monday.weekday())}")

    def test_part_done_only_accepts_post(self) -> None:
        part = self.step.parts.first()
        assert part is not None

        self.assertEqual(self.client.get(reverse("planner:part_done", args=[part.pk])).status_code, 405)

    def test_adding_a_splittable_step(self) -> None:
        self.client.post(
            reverse("planner:step_add", args=[self.chain.pk]),
            {"title": "Mock exam", "duration_minutes": "180", "splittable": "on", "min_part_minutes": "45"},
        )
        plain = self.client.post(
            reverse("planner:step_add", args=[self.chain.pk]), {"title": "Review", "duration_minutes": "30"}
        )

        mock, review = self.chain.steps.order_by("position")[1:]
        self.assertEqual((mock.splittable, mock.min_part_minutes), (True, 45))
        self.assertEqual((review.splittable, review.min_part_minutes), (False, 30))  # the default
        self.assertEqual(plain.status_code, 302)

    def test_a_minimum_longer_than_the_step_is_refused(self) -> None:
        response = self.client.post(
            reverse("planner:step_edit", args=[self.step.pk]),
            {"title": "Practice", "duration_minutes": "20", "splittable": "on", "min_part_minutes": "30"},
        )

        self.assertContains(response, "The minimum block duration can&#x27;t exceed the step duration.")

    def test_a_step_cannot_become_shorter_than_the_time_already_done(self) -> None:
        first = self.step.parts.order_by("index").first()
        assert first is not None
        first.done_at = timezone.now()
        first.save()

        response = self.client.post(
            reverse("planner:step_edit", args=[self.step.pk]), {"title": "Practice", "duration_minutes": "30"}
        )

        self.assertContains(response, "completed 60 minutes of work. The duration must be at least 60 minutes.")

    def test_editing_shows_the_split_fields(self) -> None:
        page = self.client.get(reverse("planner:step_edit", args=[self.step.pk]))

        self.assertContains(page, 'name="splittable"')
        self.assertContains(page, 'name="min_part_minutes"')


class StalePlanTests(TestCase):
    """The stored plan can fall behind (time passes, the rules change); the pages bring it up to date."""

    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_every_part_a_page_shows_is_a_stored_one(self) -> None:
        # a long step stored as one block, as an older version of the rules would have left it
        chain = make_chain(0, draining=True, opens=time(8), closes=time(22))
        step = Step.objects.create(
            series=chain, position=1, title="Ch7", duration_minutes=300, splittable=True, min_part_minutes=30
        )
        start = timezone.now() + timedelta(days=1)
        Step.objects.filter(pk=step.pk).update(start=start, end=start + timedelta(minutes=300))
        StepPart.objects.create(step=step, index=0, start=start, end=start + timedelta(minutes=300))

        page = self.client.get(reverse("planner:series_detail", args=[chain.pk]))

        parts = list(step.parts.order_by("index"))
        self.assertGreaterEqual(len(parts), 3)  # re-planned into blocks of at most the block limit
        for part in parts:
            self.assertContains(page, f"#part-{part.pk}")

    def test_the_series_list_syncs_too(self) -> None:
        chain = make_chain(1)
        Step.objects.filter(series=chain).update(start=None, end=None)  # nothing stored yet

        self.client.get(reverse("planner:series_list"))

        self.assertIsNotNone(chain.steps.get().start)
        self.assertEqual(chain.steps.get().parts.count(), 1)
