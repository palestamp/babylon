from datetime import datetime, timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from planner.models import Revision, Series, Skip, Step, StepPart
from planner.services import config
from planner.services.retention import purge

from .helpers import at, make_chain, make_work

NOW = at(12, 7, 7)
CUTOFF = NOW - timedelta(days=30)  # Sat 7 Nov, 07:00


def finish(step: Step, start: datetime, end: datetime) -> None:
    StepPart.objects.create(step=step, index=0, start=start, end=end, done_at=end)
    Step.objects.filter(pk=step.pk).update(done_at=end)


class RetentionTests(TestCase):
    def test_finished_steps_at_the_front_go_and_the_rest_are_numbered_again(self) -> None:
        chain = make_chain(4)
        first, second, third, fourth = chain.steps.order_by("position")
        finish(first, at(10, 1, 18), at(10, 1, 19))
        finish(second, at(11, 1, 18), at(11, 1, 19))
        finish(third, at(12, 1, 18), at(12, 1, 19))  # within the 30 days: kept

        purged = purge(NOW)

        self.assertEqual(purged.steps, 2)
        self.assertEqual(
            list(chain.steps.order_by("position").values_list("title", "position")), [("Step 3", 1), ("Step 4", 2)]
        )
        self.assertEqual(StepPart.objects.filter(step=third).count(), 1)
        self.assertIsNotNone(Step.objects.get(pk=fourth.pk).start)  # re-planned

    def test_a_finished_part_of_an_open_step_stays(self) -> None:
        chain = make_chain(1, 120)
        step = chain.steps.get()
        Step.objects.filter(pk=step.pk).update(splittable=True)
        StepPart.objects.create(step=step, index=0, start=at(10, 1, 18), end=at(10, 1, 19), done_at=at(10, 1, 19))

        purge(NOW)

        self.assertEqual(StepPart.objects.filter(step=step, done_at__isnull=False).count(), 1)  # 1 h of 2 is done

    def test_a_chain_whose_steps_all_ended_long_ago_goes(self) -> None:
        chain = make_chain(1)
        finish(chain.steps.get(), at(10, 1, 18), at(10, 1, 19))
        empty = make_chain(0, title="Not started yet")

        purge(NOW)

        self.assertEqual(list(Series.objects.values_list("title", flat=True)), [empty.title])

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

    def test_the_command_reports_what_it_deleted(self) -> None:
        Series.objects.create(title="Old", kind=Series.Kind.SINGLE, start=at(1, 5, 9), duration_minutes=60)
        out = StringIO()

        call_command("purge_planner", stdout=out)

        self.assertIn("Deleted 1 series", out.getvalue())
