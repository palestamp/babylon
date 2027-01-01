from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from planner.models import Step
from planner.services import scheduler
from planner.services.scheduler import Moved, replan

from .helpers import NOW, FrozenClockMixin, at, make_chain


class MoveLogTests(FrozenClockMixin, TestCase):
    def test_a_replan_inside_the_block_logs_the_steps_that_moved(self) -> None:
        chain = make_chain(2, title="Reading")
        replan(NOW)
        Step.objects.filter(series=chain, position=1).update(pinned_not_before=at(12, 8))

        with scheduler.record_moves() as moves:
            replan(NOW)

        self.assertEqual(
            [(m.label, m.before, m.after) for m in moves],
            [
                ("Reading – 1. Step 1", at(12, 7, 18), at(12, 8, 18)),
                ("Reading – 2. Step 2", at(12, 7, 19), at(12, 8, 19)),
            ],
        )

    def test_nothing_is_logged_outside_the_block_or_when_nothing_moves(self) -> None:
        make_chain(1)
        replan(NOW)

        with scheduler.record_moves() as moves:
            replan(NOW)

        self.assertEqual(moves, [])


class DescribeTests(TestCase):
    def test_a_step_moved_twice_counts_once_from_where_it_began(self) -> None:
        moves = [
            Moved(1, "A – 1. x", at(12, 7, 18), at(12, 8, 18)),
            Moved(1, "A – 1. x", at(12, 8, 18), at(12, 9, 18)),
        ]

        self.assertEqual(
            scheduler.describe_moves(moves), "Plan updated: 1 step moved: A – 1. x Mon 7 Dec 18:00 → Wed 9 Dec 18:00."
        )

    def test_a_step_that_ends_up_where_it_began_is_not_reported(self) -> None:
        moves = [Moved(1, "A", at(12, 7, 18), at(12, 8, 18)), Moved(1, "A", at(12, 8, 18), at(12, 7, 18))]

        self.assertIsNone(scheduler.describe_moves(moves))

    def test_a_new_step_is_not_a_move_but_losing_its_time_is(self) -> None:
        self.assertIsNone(scheduler.describe_moves([Moved(1, "A", None, at(12, 7, 18))]))
        self.assertIn("no time", scheduler.describe_moves([Moved(1, "A", at(12, 7, 18), None)]) or "")

    def test_only_a_few_are_listed(self) -> None:
        moves = [Moved(i, f"S{i}", at(12, 7, 18), at(12, 8, 18)) for i in range(7)]

        text = scheduler.describe_moves(moves) or ""

        self.assertIn("7 steps moved", text)
        self.assertIn("S3", text)
        self.assertNotIn("S4", text)
        self.assertIn("and 3 more", text)


class MoveMessageTests(FrozenClockMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.chain = make_chain(3, title="Reading")
        replan(NOW)
        self.first = self.chain.steps.get(position=1)

    def test_finishing_a_step_early_says_what_moved_up(self) -> None:
        response = self.client.post(reverse("planner:step_done", args=[self.first.pk]), {"done": "1"}, follow=True)

        self.assertContains(response, "Completed “Step 1”. · 2 steps rescheduled")  # the two behind it
        self.assertContains(response, '<th scope="row">Reading – 2. Step 2</th>')
        self.assertContains(response, '<td data-label="Before">Mon 7 Dec, 19:00</td>')

    def test_an_action_that_moves_nothing_says_nothing(self) -> None:
        response = self.client.post(reverse("planner:part_unpin", args=[self.first.parts.get().pk]), follow=True)

        self.assertNotContains(response, "View changes")

    def test_adding_a_step_says_nothing(self) -> None:
        response = self.client.post(
            reverse("planner:step_add", args=[self.chain.pk]), {"title": "More", "duration_minutes": "30"}, follow=True
        )

        self.assertNotContains(response, "View changes")
