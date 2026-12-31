"""How numbers and times read on the pages: the template filters and the history grid's bands."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from django.test import SimpleTestCase, override_settings

from training.services.loads import kg
from training.templatetags.training_extras import days_ago, hours_until, minutes, sets, when
from training.views.muscles import _grid_level

NOW = datetime(2026, 12, 14, 18, tzinfo=UTC)  # Monday 19:00 in Amsterdam


@override_settings(TIME_ZONE="Europe/Amsterdam")
class FilterTests(SimpleTestCase):
    def test_weights_sets_and_durations(self) -> None:
        self.assertEqual((kg(Decimal("80.00")), kg(Decimal("82.50")), kg(None)), ("80", "82.5", ""))
        self.assertEqual((sets(3.0), sets(7.5), sets(0)), ("3", "7.5", "0"))
        self.assertEqual(
            (minutes(timedelta(minutes=65)), minutes(timedelta(minutes=45)), minutes(None)),
            ("1 h 05 min", "45 min", ""),
        )

    def test_when_a_muscle_is_ready_reads_in_local_days(self) -> None:
        self.assertEqual(when(NOW + timedelta(hours=2), NOW), "today 21:00")
        self.assertEqual(when(NOW + timedelta(hours=12), NOW), "tomorrow 07:00")
        self.assertEqual(when(NOW + timedelta(days=2), NOW), "Wed 19:00")
        self.assertEqual(when(NOW + timedelta(days=8), NOW), "Tue 22 Dec")
        self.assertEqual(when(None, NOW), "")

    def test_how_long_until_and_how_long_ago(self) -> None:
        self.assertEqual(hours_until(NOW + timedelta(minutes=40), NOW), "in 40 min")
        self.assertEqual(hours_until(NOW + timedelta(hours=13, minutes=10), NOW), "in 14 h")
        self.assertEqual(hours_until(NOW + timedelta(hours=54), NOW), "in 2 d 6 h")
        self.assertEqual(hours_until(None, NOW), "")
        self.assertEqual(days_ago(NOW - timedelta(hours=2), NOW), "today")
        self.assertEqual(days_ago(NOW - timedelta(hours=20), NOW), "yesterday")
        self.assertEqual(days_ago(NOW - timedelta(days=5), NOW), "5 days ago")
        self.assertEqual(days_ago(None, NOW), "")


class GridTests(SimpleTestCase):
    def test_a_weeks_sets_fall_in_the_bands_of_the_evidence(self) -> None:
        self.assertEqual([_grid_level(n) for n in (0, 3, 5, 9.5, 10, 20, 20.5)], [0, 1, 2, 2, 3, 3, 4])
