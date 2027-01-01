"""Imported series on the pages and in the MCP tools, and the Google Calendar block of the settings page."""

from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from planner.models import GoogleSync, Series, SeriesRetime, Skip
from planner.services.google_sync import SyncResult
from planner.services.scheduler import replan
from webapp.harness import McpCase

from .dialogs import dialogs
from .helpers import NOW, PRESET, FrozenClockMixin, at, make_chain

CALENDAR = "planner@example.com"
SERVICE_ACCOUNT = "babylon@project.iam.gserviceaccount.com"


def make_imported(**fields: object) -> Series:
    """A weekly event imported from Google Calendar (Mondays 10:00, from 7 December 2026)."""
    values: dict[str, object] = {
        "title": "Standup",
        "kind": Series.Kind.RECURRING,
        "priority": 20,
        "start": at(12, 7, 10),
        "duration_minutes": 30,
        "rrule": "FREQ=WEEKLY",
        "google_event_id": "standup",
        "google_url": "https://calendar.google.com/event?eid=standup",
    }
    return Series.objects.create(**{**values, **fields})


class PageCase(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.series = make_imported()
        replan(NOW)


class SeriesPageTests(PageCase):
    def test_it_says_where_it_comes_from_and_offers_no_changes_of_time(self) -> None:
        page = self.client.get(reverse("planner:series_detail", args=(self.series.pk,))).content.decode()

        self.assertIn("from Google Calendar", page)
        self.assertIn("https://calendar.google.com/event?eid=standup", page)
        self.assertNotIn("planner:series_delete", page)
        self.assertNotIn(reverse("planner:series_delete", args=(self.series.pk,)), page)
        self.assertNotIn(reverse("planner:place"), page)
        self.assertNotIn(reverse("planner:occurrence_skip", args=(self.series.pk,)), page)

    def test_the_edit_page_has_only_what_is_yours(self) -> None:
        url = reverse("planner:series_edit", args=(self.series.pk,))
        page = self.client.get(url).content.decode()
        self.assertNotIn(reverse("planner:series_delete", args=(self.series.pk,)), page)

        self.assertNotIn('name="priority"', page)
        self.assertNotIn('name="title"', page)
        self.assertNotIn('name="rrule"', page)

        response = self.client.post(
            url, {"priority": 5, "draining": "on", "color": PRESET, "show_on_year": "on", "title": "Ignored"}
        )

        self.assertEqual(response.status_code, 302)
        self.series.refresh_from_db()
        self.assertEqual((self.series.priority, self.series.draining, self.series.title), (20, True, "Standup"))
        self.assertTrue(self.series.show_on_year)

    def test_moving_or_skipping_an_occurrence_is_refused(self) -> None:
        response = self.client.post(
            reverse("planner:occurrence_skip", args=(self.series.pk,)),
            {"start": at(12, 14, 10).isoformat()},
            follow=True,
        )

        self.assertContains(response, "is synced from Google Calendar")
        self.assertFalse(self.series.skips.exists())

    def test_deleting_it_or_restoring_what_google_changed_is_refused_politely(self) -> None:
        """The pages don't offer these, but a page opened before the import still can."""
        skip = Skip.objects.create(series=self.series, original_start=at(12, 14, 10))
        retime = SeriesRetime.objects.create(series=self.series, effective_from=at(12, 21, 10), duration_minutes=30)
        detail = reverse("planner:series_detail", args=(self.series.pk,))

        deleted = self.client.post(reverse("planner:series_delete", args=(self.series.pk,)))
        self.assertEqual((deleted.status_code, deleted["HX-Redirect"]), (200, detail))
        self.assertContains(self.client.get(detail), "is synced from Google Calendar")
        for url in (
            reverse("planner:occurrence_restore", args=(skip.pk,)),
            reverse("planner:retime_remove", args=(retime.pk,)),
        ):
            with self.subTest(url):
                self.assertContains(self.client.post(url, follow=True), "is synced from Google Calendar")
        self.assertTrue(Series.objects.filter(pk=self.series.pk).exists())
        self.assertEqual((self.series.skips.count(), self.series.retimes.count()), (1, 1))

    def test_the_week_dialog_links_to_google_and_cannot_reschedule_it(self) -> None:
        page = self.client.get(reverse("planner:week")).content.decode()

        panels = dialogs(page).values()
        self.assertTrue(all(panel["google_url"] for panel in panels if panel.get("imported")))
        self.assertTrue(any(panel.get("imported") for panel in panels))
        self.assertNotIn("data-move=", page)
        self.assertFalse([panel for panel in panels if "move" in panel])

    def test_imported_events_look_different_from_your_own_on_the_week_and_the_list(self) -> None:
        Series.objects.create(
            title="Lunch", kind=Series.Kind.SINGLE, priority=5, start=at(12, 8, 12), duration_minutes=60
        )
        replan(NOW)

        week = self.client.get(reverse("planner:week")).content.decode()
        listing = self.client.get(reverse("planner:series_list")).content.decode()

        blocks = [chunk.split(">", 1)[0] for chunk in week.split('<button type="button" class="week-event')[1:]]
        standup = next(block for block in blocks if "Standup" in block)
        lunch = next(block for block in blocks if "Lunch" in block)
        self.assertIn(" google", standup.split('"', 1)[0])  # the triangle in its corner
        self.assertIn("from Google Calendar", standup)
        self.assertNotIn("google", lunch.split('"', 1)[0])
        said = '<span class="visually-hidden">from Google Calendar</span>'
        self.assertEqual(week.count(said), 2)  # one Standup this week, and the dialog's template
        self.assertEqual(listing.count(said), 1)
        page = self.client.get(reverse("planner:series_detail", args=(self.series.pk,))).content.decode()
        self.assertEqual(page.count(">Synced from Google Calendar</span>"), 1)
        for html in (week, listing, page):
            self.assertNotIn(">g</span>", html)
        self.assertTrue(any(panel.get("imported") for panel in dialogs(week).values()))  # and its panel says so
        self.assertEqual(listing.count('<tr class="google">'), 1)
        mine, folded = listing.split('<details class="google-fold">')
        self.assertIn("Lunch", mine)
        self.assertNotIn("Standup", mine)  # Google's events are folded away, closed
        self.assertIn("Standup", folded)
        self.assertIn("<summary>Synced events (1)</summary>", folded)


class SettingsBlockTests(PageCase):
    def test_off_without_settings(self) -> None:
        page = self.client.get(reverse("planner:settings")).content.decode()

        self.assertIn("GOOGLE_SERVICE_ACCOUNT_FILE", page)
        self.assertNotIn(reverse("planner:google_sync"), page)

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_CALENDAR_ID=CALENDAR)
    def test_on_it_shows_the_address_to_share_with_and_how_the_last_sync_went(self) -> None:
        GoogleSync.objects.create(calendar_id=CALENDAR, tried_at=NOW, error="The calendar isn't shared.")
        with patch("planner.services.google_sync.client", return_value=MagicMock(email=SERVICE_ACCOUNT)):
            page = self.client.get(reverse("planner:settings")).content.decode()

        self.assertIn(CALENDAR, page)
        self.assertIn(SERVICE_ACCOUNT, page)
        self.assertIn("The calendar isn&#x27;t shared.", page)
        self.assertIn("<td>Imported events</td><td>1</td>", page)
        self.assertIn(reverse("planner:google_sync"), page)

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_CALENDAR_ID=CALENDAR)
    def test_sync_now_reports_what_it_did(self) -> None:
        with patch("planner.services.google_sync.sync", return_value=SyncResult(created=2)) as sync:
            response = self.client.post(reverse("planner:google_sync"), follow=True)

        sync.assert_called_once_with()
        self.assertRedirects(response, reverse("planner:settings") + "#google")
        self.assertContains(response, "Calendars synced at 07:00.")

    @override_settings(GOOGLE_SERVICE_ACCOUNT_FILE="/keys/google.json", GOOGLE_CALENDAR_ID=CALENDAR)
    def test_sync_now_reports_a_failure(self) -> None:
        with patch("planner.services.google_sync.sync", return_value=SyncResult(error="Google is down.")):
            response = self.client.post(reverse("planner:google_sync"), follow=True)

        self.assertContains(response, "Google Calendar sync failed: Google is down.")

    def test_sync_now_without_settings(self) -> None:
        response = self.client.post(reverse("planner:google_sync"), follow=True)

        self.assertContains(response, "Google Calendar is not configured.")

    def test_sync_now_is_a_post(self) -> None:
        self.assertEqual(self.client.get(reverse("planner:google_sync")).status_code, 405)


class ImportedToolTests(FrozenClockMixin, McpCase):
    def setUp(self) -> None:
        super().setUp()
        self.series = make_imported()
        make_chain(1, title="Reading")
        replan(NOW)
        self.grant("planner:read", "planner:write")

    def test_the_reads_say_it_comes_from_google(self) -> None:
        plan = self.text("planner_plan")
        series = self.text("planner_series")

        standup = next(line for line in plan.splitlines() if "\tStandup\t" in line)
        self.assertIn("google", standup.split("\t")[10])
        self.assertIn("from Google Calendar, read-only", series)

    def test_only_its_priority_and_draining_change(self) -> None:
        text, is_error = self.call("planner_update_series", series=f"s{self.series.pk}", title="Renamed")

        self.assertTrue(is_error)
        self.assertIn("only its priority and draining", text)

        text = self.text("planner_update_series", series=f"s{self.series.pk}", priority=3, draining=True)

        self.series.refresh_from_db()
        self.assertEqual((self.series.priority, self.series.draining, self.series.title), (3, True, "Standup"))
        self.assertIn("Changed draining, priority", text)

    def test_its_occurrences_cannot_be_moved_or_skipped(self) -> None:
        for name, arguments in (
            ("planner_move_occurrence", {"start": "2026-12-14 12:00"}),
            ("planner_skip_occurrence", {}),
        ):
            with self.subTest(name):
                text, is_error = self.call(
                    name, series=f"s{self.series.pk}", occurrence="2026-12-14 10:00", **arguments
                )
                self.assertTrue(is_error)
                self.assertIn("is synced from Google Calendar", text)
