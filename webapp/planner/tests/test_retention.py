from datetime import datetime, timedelta
from io import StringIO
from typing import Any

from django.core.management import call_command
from django.test import TestCase

from planner.models import Label, LabelTime, LabelTimeSkip, Revision, Series, Skip, Step, StepPart
from planner.services import config
from planner.services.retention import purge

from .helpers import at, make_chain, make_work

NOW = at(12, 7, 7)
CUTOFF = NOW - timedelta(days=30)  # Sat 7 Nov, 07:00


def finish(step: Step, start: datetime, end: datetime) -> None:
    StepPart.objects.create(step=step, index=0, start=start, end=end, done_at=end)
    Step.objects.filter(pk=step.pk).update(done_at=end)


class RetentionTests(TestCase):
    def test_a_chain_in_progress_is_never_touched(self) -> None:
        chain = make_chain(3)
        first, second, _ = chain.steps.order_by("position")
        finish(first, at(9, 1, 18), at(9, 1, 19))
        finish(second, at(10, 1, 18), at(10, 1, 19))  # both long ago, but step 3 is still open
        split = make_chain(1, 120, title="Split")
        step = split.steps.get()
        StepPart.objects.create(step=step, index=0, start=at(10, 1, 18), end=at(10, 1, 19), done_at=at(10, 1, 19))

        purge(NOW)

        self.assertEqual(list(chain.steps.order_by("position").values_list("position", flat=True)), [1, 2, 3])
        self.assertEqual(StepPart.objects.filter(done_at__isnull=False).count(), 3)

    def test_a_completed_chain_goes_once_its_last_step_ended_before_the_cutoff(self) -> None:
        done = make_chain(2, title="Done long ago")
        first, second = done.steps.order_by("position")
        finish(first, at(9, 1, 18), at(9, 1, 19))
        finish(second, at(10, 1, 18), at(10, 1, 19))
        recent = make_chain(2, title="Done recently")
        first, second = recent.steps.order_by("position")
        finish(first, at(9, 1, 18), at(9, 1, 19))
        finish(second, at(12, 1, 18), at(12, 1, 19))
        make_chain(0, title="Not started yet")

        purged = purge(NOW)

        self.assertEqual(purged.series, 1)
        self.assertEqual(set(Series.objects.values_list("title", flat=True)), {"Done recently", "Not started yet"})
        self.assertFalse(StepPart.objects.filter(step__series=done).exists())

    def test_past_events_go_and_current_ones_keep_only_recent_changes(self) -> None:
        Series.objects.create(title="Old", kind=Series.Kind.SINGLE, start=at(10, 1, 9), duration_minutes=60)
        moved = Series.objects.create(title="Moved", kind=Series.Kind.SINGLE, start=at(10, 1, 9), duration_minutes=60)
        Skip.objects.create(series=moved, original_start=at(10, 1, 9), moved_to=at(12, 20, 9))  # still to come
        make_work(title="Ended", start=at(9, 7, 9), until=at(10, 30, 9))
        work = make_work(start=at(9, 7, 9))
        Skip.objects.create(series=work, original_start=at(10, 5, 9))  # long ago
        Skip.objects.create(series=work, original_start=at(10, 6, 9), moved_to=at(11, 20, 9))  # moved into the 30 days
        recent = Skip.objects.create(series=work, original_start=at(12, 1, 9))

        purged = purge(NOW)

        self.assertEqual(set(Series.objects.values_list("title", flat=True)), {"Moved", "Work"})
        self.assertEqual(purged.series, 2)
        self.assertEqual(set(Skip.objects.filter(series=work)), {recent, Skip.objects.get(moved_to=at(11, 20, 9))})

    def test_times_of_labels_that_ended_go_and_the_labels_stay(self) -> None:
        label = Label.objects.create(name="Work")
        label.times.create(start=at(10, 1, 9), duration_minutes=60)
        label.times.create(start=at(9, 7, 9), duration_minutes=60, rrule="FREQ=DAILY", until=at(10, 30, 9))
        kept = label.times.create(start=at(9, 7, 9), duration_minutes=60, rrule="FREQ=DAILY")
        kept.skips.create(original_start=at(10, 5, 9))
        recent = kept.skips.create(original_start=at(12, 1, 9))

        purged = purge(NOW)

        self.assertEqual((purged.series, purged.label_times, purged.occurrences), (0, 2, 1))
        self.assertEqual((LabelTime.objects.get(), LabelTimeSkip.objects.get()), (kept, recent))
        self.assertTrue(Label.objects.exists())

    def test_an_ended_series_stays_while_an_occurrence_of_it_is_still_to_come(self) -> None:
        course = make_work(title="Course", start=at(9, 7, 9), until=at(10, 30, 9))
        Skip.objects.create(series=course, original_start=at(10, 30, 9), moved_to=at(12, 20, 9))

        purge(NOW)

        self.assertTrue(Series.objects.filter(title="Course").exists())

    def test_old_undo_snapshots_go(self) -> None:
        Revision.objects.create(label="old", data="[]")
        Revision.objects.filter(label="old").update(created=CUTOFF - timedelta(minutes=1))
        Revision.objects.create(label="new", data="[]")
        Revision.objects.filter(label="new").update(created=NOW)

        self.assertEqual(purge(NOW).revisions, 1)
        self.assertEqual(list(Revision.objects.values_list("label", flat=True)), ["new"])

    def test_zero_keeps_everything(self) -> None:
        Series.objects.create(title="Old", kind=Series.Kind.SINGLE, start=at(1, 5, 9), duration_minutes=60)
        config.save({"history_days": 0})

        purge(NOW)

        self.assertTrue(Series.objects.exists())

    def test_a_synced_event_goes_a_week_after_it_ended_whatever_the_setting(self) -> None:
        def event(title: str, start: datetime, google: bool = True, **fields: Any) -> Series:
            fields = {"kind": Series.Kind.SINGLE, "duration_minutes": 60, **fields}
            return Series.objects.create(title=title, start=start, google_event_id=title if google else None, **fields)

        for days in (30, 0, 3):
            with self.subTest(history_days=days):
                Series.objects.all().delete()
                config.save({"history_days": days})
                event("Ended 8 days ago", at(11, 29, 6))
                event("Ended 6 days ago", at(12, 1, 9))
                event("To come", at(12, 20, 9))
                event("Yours, 8 days ago", at(11, 29, 6), google=False)
                weekly: dict[str, Any] = {"kind": Series.Kind.RECURRING, "rrule": "FREQ=WEEKLY"}
                event("Goes on", at(9, 7, 9), **weekly)
                event("Went on until then", at(9, 7, 9), until=at(11, 23, 9), **weekly)

                purge(NOW)

                left = {"To come", "Goes on"}
                if days != 3:  # shorter than a week: it holds for all
                    left |= {"Ended 6 days ago", "Yours, 8 days ago"}
                self.assertEqual(set(Series.objects.values_list("title", flat=True)), left)

    def test_old_busy_times_of_the_work_calendar_go_too(self) -> None:
        series = Series.objects.create(title="Work calendar", kind=Series.Kind.BUSY)
        for day in (1, 29):
            series.busy_times.create(start=at(11, day, 9), end=at(11, day, 10))
        kept = series.busy_times.create(start=at(12, 4, 9), end=at(12, 4, 10))

        purge(NOW)

        self.assertEqual(series.busy_times.get(), kept)
        self.assertTrue(Series.objects.filter(pk=series.pk).exists())

    def test_the_command_reports_what_it_deleted(self) -> None:
        Series.objects.create(title="Old", kind=Series.Kind.SINGLE, start=at(1, 5, 9), duration_minutes=60)
        out = StringIO()

        call_command("purge_planner", stdout=out)

        self.assertIn("Deleted 1 series", out.getvalue())
