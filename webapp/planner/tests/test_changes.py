"""The message after a change: which steps moved, which got into trouble."""

from dataclasses import replace

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Revision, Step
from planner.services.changes import State, compare, headline
from planner.services.scheduler import replan

from .helpers import NOW, FrozenClockMixin, at, make_chain

ON_TIME = State("Reading", "1. One", at(12, 7, 18), at(12, 7, 19), late=False, unplaceable=False, done=False)


class CompareTests(TestCase):
    def said(self, old: State | None, new: State) -> list[tuple[str, str, str]]:
        rows = compare({} if old is None else {1: old}, {1: new})
        return [(row.before, row.after, row.trouble) for row in rows]

    def test_a_step_that_stayed_as_it_was_is_not_news(self) -> None:
        self.assertEqual(self.said(ON_TIME, ON_TIME), [])

    def test_late_without_moving(self) -> None:
        late = replace(ON_TIME, end=at(12, 9, 10), late=True)

        self.assertEqual(
            self.said(ON_TIME, late), [("Mon 7 Dec, 18:00", "Mon 7 Dec, 18:00, ends Wed 9 Dec, 10:00", "now late")]
        )

    def test_already_late_and_moving_again_is_only_a_move(self) -> None:
        late = replace(ON_TIME, late=True)

        self.assertEqual(
            self.said(late, replace(late, start=at(12, 8, 18))), [("Mon 7 Dec, 18:00", "Tue 8 Dec, 18:00", "")]
        )

    def test_losing_and_getting_back_a_slot(self) -> None:
        nowhere = replace(ON_TIME, start=None, end=None, unplaceable=True)
        pinned_out = replace(ON_TIME, start=None, end=None, late=True)

        self.assertEqual(self.said(ON_TIME, nowhere), [("Mon 7 Dec, 18:00", "Unscheduled", "now unscheduled")])
        self.assertEqual(self.said(nowhere, ON_TIME), [("Unscheduled", "Mon 7 Dec, 18:00", "")])
        self.assertEqual(self.said(ON_TIME, pinned_out), [("Mon 7 Dec, 18:00", "Unscheduled", "now late")])

    def test_a_new_step_has_not_moved_but_its_trouble_is_said(self) -> None:
        self.assertEqual(self.said(None, ON_TIME), [])
        self.assertEqual(self.said(None, replace(ON_TIME, late=True))[0][::2], ("New", "now late"))

    def test_the_step_just_ticked_off_is_left_out(self) -> None:
        self.assertEqual(self.said(ON_TIME, replace(ON_TIME, start=at(12, 7, 7), done=True)), [])

    def test_every_step_is_listed_and_counted(self) -> None:
        before = {n: replace(ON_TIME, step=f"{n}. S") for n in range(1, 8)}
        after = {n: replace(state, start=at(12, 7 + n, 18)) for n, state in before.items()}
        after[7] = replace(after[7], late=True)

        rows = compare(before, after)

        self.assertEqual([row.step for row in rows], [f"{n}. S" for n in range(1, 8)])
        self.assertEqual(headline(rows), ["7 steps rescheduled", "1 step now late"])
        self.assertEqual(headline([]), [])


class MessageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))

    def budget(self, minutes: int) -> str:
        data = {"date": "2026-12-07", "minutes": str(minutes), "next": "/planner/"}
        return self.client.post(reverse("planner:day_budget"), data, follow=True).content.decode()

    def test_the_change_is_said_in_its_own_words_with_what_moved(self) -> None:
        chain = make_chain(2, title="Reading")
        chain.draining = True
        chain.save()
        replan(NOW)

        page = self.budget(0)

        self.assertRegex(
            page, r"Monday&#x27;s energy budget changed to 0 minutes\. · [12] steps? (rescheduled|now unscheduled)"
        )
        self.assertIn('<th scope="row">Reading – 1. Step 1</th>', page)
        self.assertEqual(page.count('class="undo-form"'), 1)

    def test_nothing_moved_leaves_the_confirmation_and_undo(self) -> None:
        page = self.budget(60)

        self.assertIn("Monday&#x27;s energy budget changed to 1 hour.", page)
        self.assertNotIn("View changes", page)
        self.assertEqual(Revision.objects.count(), 1)

    def test_titles_are_escaped(self) -> None:
        make_chain(2, title="<b>x</b>")
        replan(NOW)
        first = Step.objects.get(position=1)

        page = self.client.post(reverse("planner:step_done", args=[first.pk]), {"done": "1"}, follow=True)

        self.assertContains(page, "&lt;b&gt;x&lt;/b&gt; – 2.")
        self.assertNotContains(page, "<b>x</b>")
