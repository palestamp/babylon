from dataclasses import replace
from datetime import timedelta

from django.test import TestCase

from planner.models import Series, Step
from planner.services import config
from planner.services.scheduler import Limits, stored_limits

from .helpers import at
from .test_history import add_part, add_step, open_day_chain, run, spans

FREEZE = Limits(freeze=timedelta(hours=24))
NOW = at(12, 7, 8)


class FreezeTests(TestCase):
    def setUp(self) -> None:
        self.chain = open_day_chain()
        self.steps = [add_step(self.chain) for _ in range(3)]
        add_part(self.steps[0], 0, at(12, 7, 9), at(12, 7, 10))  # planned later today
        add_part(self.steps[1], 0, at(12, 7, 14), at(12, 7, 15))  # also today
        add_part(self.steps[2], 0, at(12, 9, 10), at(12, 9, 11))  # two days away

    def test_parts_within_the_horizon_keep_their_time_and_the_rest_follows(self) -> None:
        result = run(NOW, FREEZE)

        self.assertEqual(spans(result, self.steps[0]), [(at(12, 7, 9), at(12, 7, 10))])
        self.assertEqual(spans(result, self.steps[1]), [(at(12, 7, 14), at(12, 7, 15))])
        self.assertEqual(spans(result, self.steps[2]), [(at(12, 7, 15), at(12, 7, 16))])  # beyond it: placed after

    def test_without_a_horizon_everything_moves_up(self) -> None:
        result = run(NOW)

        self.assertEqual([spans(result, s)[0][0] for s in self.steps], [at(12, 7, 8), at(12, 7, 9), at(12, 7, 10)])

    def test_a_frozen_part_yields_to_something_of_higher_priority(self) -> None:
        Series.objects.create(
            title="Dentist", kind=Series.Kind.SINGLE, priority=90, start=at(12, 7, 14), duration_minutes=60
        )

        result = run(NOW, FREEZE)

        self.assertEqual(spans(result, self.steps[0]), [(at(12, 7, 9), at(12, 7, 10))])
        self.assertEqual(spans(result, self.steps[1]), [(at(12, 7, 10), at(12, 7, 11))])  # its time is taken

    def test_a_moved_step_is_not_frozen(self) -> None:
        Step.objects.filter(pk=self.steps[0].pk).update(pinned_not_before=at(12, 7, 12))

        result = run(NOW, FREEZE)

        self.assertEqual(spans(result, self.steps[0]), [(at(12, 7, 12), at(12, 7, 13))])

    def test_a_missed_part_is_placed_again(self) -> None:
        result = run(at(12, 7, 10, 30), FREEZE)

        self.assertEqual(spans(result, self.steps[0]), [(at(12, 7, 10, 30), at(12, 7, 11, 30))])

    def test_a_step_is_only_frozen_when_the_ones_before_it_are(self) -> None:
        Step.objects.filter(pk=self.steps[0].pk).update(pinned_not_before=None)
        self.steps[0].parts.update(start=at(12, 9, 9), end=at(12, 9, 10))  # step 1 is outside the horizon now

        result = run(NOW, FREEZE)

        self.assertEqual(spans(result, self.steps[0]), [(at(12, 7, 8), at(12, 7, 9))])
        self.assertEqual(spans(result, self.steps[1]), [(at(12, 7, 9), at(12, 7, 10))])  # not held at 14:00

    def test_a_frozen_part_cannot_block_a_prerequisite(self) -> None:
        prerequisite = open_day_chain(not_before=at(12, 7, 10))
        first = add_step(prerequisite)
        self.chain.depends_on.add(prerequisite)
        result = run(NOW, FREEZE)
        self.assertEqual(spans(result, first), [(at(12, 7, 10), at(12, 7, 11))])
        self.assertEqual(spans(result, self.steps[0]), [(at(12, 7, 11), at(12, 7, 12))])

    def test_a_pinned_part_still_holds_over_the_horizon_rules(self) -> None:
        self.steps[0].parts.update(pinned=True)

        self.assertEqual(spans(run(NOW), self.steps[0]), [(at(12, 7, 9), at(12, 7, 10))])  # no horizon needed

    def test_only_pins_survive_a_day_with_no_energy(self) -> None:
        self.chain.draining = True
        self.chain.save()
        self.steps[0].parts.update(pinned=True)
        result = run(NOW, replace(FREEZE, days={NOW.date(): timedelta()}))
        self.assertEqual(spans(result, self.steps[0]), [(at(12, 7, 9), at(12, 7, 10))])
        self.assertEqual(spans(result, self.steps[1])[0][0], at(12, 8))

    def test_frozen_parts_share_the_daily_budget(self) -> None:
        self.chain.draining = True
        self.chain.save()
        result = run(NOW, replace(FREEZE, daily=timedelta(hours=1)))
        self.assertEqual(spans(result, self.steps[0])[0][0], at(12, 7, 9))
        self.assertEqual(spans(result, self.steps[1])[0][0], at(12, 8))

    def test_a_smaller_block_limit_releases_a_frozen_part(self) -> None:
        self.steps[0].splittable = True
        self.steps[0].min_part_minutes = 30
        self.steps[0].save()
        result = run(NOW, replace(FREEZE, block=timedelta(minutes=30)))
        self.assertEqual(spans(result, self.steps[0]), [(NOW, at(12, 7, 8, 30)), (at(12, 7, 8, 30), at(12, 7, 9))])

    def test_freezing_a_part_cannot_leave_less_than_a_minimum_part(self) -> None:
        step = self.steps[0]
        step.duration_minutes, step.splittable, step.min_part_minutes = 70, True, 30
        step.save()
        self.assertEqual(spans(run(NOW, FREEZE), step), [(NOW, at(12, 7, 9, 10))])


class FreezeSettingTests(TestCase):
    def test_the_setting_is_off_by_default_and_read_in_hours(self) -> None:
        self.assertEqual(stored_limits().freeze, timedelta())

        config.save({"freeze_hours": 12})

        self.assertEqual(stored_limits().freeze, timedelta(hours=12))
