import contextlib
import json

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Revision, Series, Setting, Skip, Step, StepPart
from planner.services import editing, history
from planner.services.editing import PlannerError
from planner.services.scheduler import replan

from .helpers import NOW, FrozenClockMixin, at, make_chain, make_work


class HistoryServiceTests(FrozenClockMixin, TestCase):
    def change(self, label: str, action) -> Revision | None:  # type: ignore[no-untyped-def]
        before = history.capture()
        action()
        return history.record_if_changed(label, before)

    def test_undoing_a_move_puts_the_part_back_to_automatic_planning(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        part = chain.steps.order_by("position").last().parts.get()  # type: ignore[union-attr]
        automatic = part.start

        revision = self.change("moved a part", lambda: editing.place_part(part, at(12, 9, 19)))
        assert revision is not None
        part.refresh_from_db()
        self.assertTrue(part.pinned)

        self.assertEqual(history.undo(revision.pk), "moved a part")

        part.refresh_from_db()
        self.assertEqual((part.start, part.pinned), (automatic, False))
        self.assertFalse(Revision.objects.exists())

    def test_undoing_partly_done_brings_back_the_whole_part(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        part = StepPart.objects.get(step__series=chain)

        revision = self.change("finished some of a part", lambda: editing.set_part_partly_done(part, 20, "tomorrow"))
        assert revision is not None
        history.undo(revision.pk)

        restored = StepPart.objects.get(step__series=chain)
        self.assertEqual((restored.pk, restored.done_at), (part.pk, None))
        self.assertIsNone(Step.objects.get(series=chain).pinned_not_before)

    def test_a_change_saved_before_a_field_was_dropped_still_undoes(self) -> None:
        make_chain(1, title="Theory", opens=None, closes=None)
        saved = json.loads(history.capture())
        records = [saved[name] for name in history.UNNAMED]  # and from when it was one list per model
        records[0][0]["fields"]["min_gap_minutes"] = 90  # a field series used to have
        revision = Revision.objects.create(label="old change", data=json.dumps(records))

        self.assertEqual(history.undo(revision.pk), "old change")

        self.assertEqual(Series.objects.get().title, "Theory")

    def test_undoing_a_delete_brings_back_the_series_its_steps_and_what_it_waited_for(self) -> None:
        theory = make_chain(2, title="Theory")
        practice = make_chain(1, title="Practice")
        practice.depends_on.add(theory)
        replan(NOW)
        ids = (practice.pk, [step.pk for step in theory.steps.all()], [part.pk for part in StepPart.objects.all()])
        make_work()
        Skip.objects.create(
            series=Series.objects.get(title="Work"), original_start=at(12, 8, 9), moved_to=at(12, 8, 10)
        )
        Setting.objects.create(key="max_daily_minutes", value=200)

        revision = self.change("deleted a series", lambda: editing.delete_series(theory))
        self.assertFalse(Series.objects.filter(title="Theory").exists())
        assert revision is not None
        history.undo(revision.pk)

        self.assertEqual(
            (
                practice.pk,
                [s.pk for s in Series.objects.get(title="Theory").steps.all()],
                [p.pk for p in StepPart.objects.all()],
            ),
            ids,
        )
        self.assertEqual(
            list(Series.objects.get(pk=practice.pk).depends_on.all()), [Series.objects.get(title="Theory")]
        )
        self.assertEqual((Skip.objects.count(), Setting.objects.get().value), (1, 200))

    def test_a_refusal_or_a_replan_alone_records_nothing(self) -> None:
        chain = make_chain(2)
        replan(NOW)
        StepPart.objects.filter(step__series=chain, step__position=1).update(pinned=True)
        second = chain.steps.order_by("position").last().parts.get()  # type: ignore[union-attr]

        def refused() -> None:
            with contextlib.suppress(PlannerError):
                editing.place_part(second, at(12, 7, 17))

        self.assertIsNone(self.change("moved a part", refused))
        self.assertIsNone(self.change("nothing", lambda: replan(at(12, 7, 9))))

    def test_only_the_newest_thirty_are_kept_and_a_stale_button_is_refused(self) -> None:
        series = make_work()
        revisions = [
            self.change("renamed", lambda n=number: Series.objects.filter(pk=series.pk).update(title=f"Work {n}"))
            for number in range(history.KEEP + 3)
        ]

        self.assertEqual(Revision.objects.count(), history.KEEP)
        stale = revisions[-2]
        assert stale is not None
        with self.assertRaisesMessage(PlannerError, "newer change"):
            history.undo(stale.pk)

    def test_nothing_to_undo(self) -> None:
        with self.assertRaisesMessage(PlannerError, "Nothing to undo"):
            history.undo()

    def test_finished_work_and_its_reopening_are_both_undoable(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        step = chain.steps.get()

        revision = self.change("finished a step", lambda: editing.set_done(step, True, at(12, 7, 18, 30)))
        assert revision is not None
        history.undo(revision.pk)

        step.refresh_from_db()
        self.assertIsNone(step.done_at)
        self.assertIsInstance(Step.objects.get(pk=step.pk).start, type(NOW))


class UndoViewTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def test_a_change_leaves_an_undo_button_and_undo_restores_it(self) -> None:
        chain = make_chain(1)
        replan(NOW)
        part = chain.steps.get().parts.get()
        automatic = part.start

        page = self.client.post(
            reverse("planner:place"),
            {"kind": "part", "id": part.pk, "when_0": "2026-12-09", "when_1": "19:00", "next": "/planner/"},
            follow=True,
        )

        self.assertContains(page, "Fixed “Step 1” on Wednesday at 19:00.")
        self.assertContains(page, 'class="undo-form"')
        revision = Revision.objects.get()
        undone = self.client.post(reverse("planner:undo"), {"revision": revision.pk, "next": "/planner/"}, follow=True)
        self.assertContains(undone, "Undid: changed a time")
        part.refresh_from_db()
        self.assertEqual(part.start, automatic)

    def test_nothing_is_recorded_for_a_refusal_and_a_foreign_next_is_ignored(self) -> None:
        response = self.client.post(reverse("planner:undo"), {"next": "https://example.com/"}, follow=True)

        self.assertContains(response, "Nothing to undo")
        self.assertEqual(response.redirect_chain[-1][0], "/planner/")

    def test_a_stale_button_is_refused_politely(self) -> None:
        series = make_work()
        for title in ("A", "B"):
            before = history.capture()
            Series.objects.filter(pk=series.pk).update(title=title)
            history.record_if_changed("renamed", before)
        oldest = Revision.objects.last()
        assert oldest is not None

        response = self.client.post(reverse("planner:undo"), {"revision": oldest.pk}, follow=True)

        self.assertContains(response, "undo that one first")
        self.assertEqual(Revision.objects.count(), 2)

    def test_the_page_has_the_undo_shortcut_form(self) -> None:
        page = self.client.get(reverse("planner:series_list"))

        self.assertContains(page, 'id="undo-form"')
