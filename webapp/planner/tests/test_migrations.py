"""Migrations that change what you entered."""

import json
from datetime import date, time
from typing import Any

from django.core import serializers
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from planner.models import DayBudget, Label, LabelTime, Revision, Series, Setting
from planner.services import history
from planner.services.local_time import wall

BEFORE, AFTER = [("planner", "0020_label")], [("planner", "0021_chain_hours_to_labels")]


class ChainHoursTests(TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        executor = MigrationExecutor(connection)
        self.addCleanup(self.migrate)
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        self.series: Any = apps.get_model("planner", "Series")
        self.revision: Any = apps.get_model("planner", "Revision")

    def migrate(self) -> None:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def chain(self, title: str, opens: time | None, closes: time | None) -> Any:
        return self.series.objects.create(
            title=title, kind="chain", color="#123456", window_start=opens, window_end=closes
        )

    def test_the_hours_of_a_chain_become_its_label(self) -> None:
        both = self.chain("Ulysses", time(20), time(23, 30))
        late = self.chain("Ulysses", time(18), None)
        early = self.chain("x" * 200, None, time(9))
        free = self.chain("Free", None, None)

        self.migrate()

        def label(chain: Any) -> Label:
            found = Series.objects.get(pk=chain.pk).label
            assert found is not None
            return found

        given = {}
        for name, chain in {"both": both, "late": late, "early": early}.items():
            lies = label(chain).times.get()
            given[name] = (wall(lies.start).time(), lies.duration_minutes, lies.rrule)
        self.assertEqual(
            given,
            {
                "both": (time(20), 210, "FREQ=DAILY"),
                "late": (time(18), 360, "FREQ=DAILY"),
                "early": (time(0), 540, "FREQ=DAILY"),
            },
        )
        self.assertEqual((label(both).name, label(both).color), ("Ulysses", "#123456"))
        self.assertEqual((label(late).name, label(early).name), ("Ulysses 2", "x" * 60))
        self.assertIsNone(Series.objects.get(pk=free.pk).label)

    def test_undoing_an_older_change_keeps_the_hours(self) -> None:
        kept, gone = self.chain("Kept", time(20), time(22)), self.chain("Gone", time(8), time(9))
        rows = serializers.serialize("python", self.series.objects.order_by("pk"))
        others: dict[str, list[Any]] = {name: [] for name in history.UNNAMED if name != "Series"}
        for data in ({"Series": rows, **others}, [rows, *others.values()]):  # by name, and as it was before that
            self.revision.objects.create(label="older", data=json.dumps(data, cls=DjangoJSONEncoder))
        gone.delete()

        self.migrate()

        self.assertEqual(set(Label.objects.values_list("name", flat=True)), {"Kept"})
        for _ in range(Revision.objects.count()):
            history.undo()
            hours = {
                series.title: wall(series.label.times.get().start).time()
                for series in Series.objects.select_related("label")
                if series.label is not None
            }
            self.assertEqual(hours, {"Kept": time(20), "Gone": time(8)})
        self.assertEqual(LabelTime.objects.count(), 2)
        self.assertEqual(Series.objects.get(title="Kept").pk, kept.pk)


class EnergyLimitTests(TransactionTestCase):
    """0 was "no limit" for every day; now it is none, and no limit is a value of its own."""

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.migrate, None)
        self.old = self.migrate("0031_plain_hints")

    def migrate(self, name: str | None) -> Any:
        executor = MigrationExecutor(connection)
        target = [("planner", name)] if name else executor.loader.graph.leaf_nodes()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def snapshot(self, value: int) -> str:
        fields = {"key": "max_daily_minutes", "value": value}
        return json.dumps({"Setting": [{"model": "planner.setting", "pk": 1, "fields": fields}]})

    def test_no_limit_stays_no_limit_also_in_what_undo_restores(self) -> None:
        self.old.get_model("planner", "Setting").objects.create(key="max_daily_minutes", value=0)
        self.old.get_model("planner", "Setting").objects.create(key="max_block_minutes", value=0)
        self.old.get_model("planner", "DayBudget").objects.create(date=date(2026, 12, 7), minutes=0)
        self.old.get_model("planner", "Revision").objects.create(label="older", data=self.snapshot(0))

        self.migrate(None)

        self.assertEqual(
            dict(Setting.objects.values_list("key", "value")), {"max_daily_minutes": -1, "max_block_minutes": 0}
        )
        self.assertEqual(DayBudget.objects.get().minutes, 0)  # of one day it always was none
        self.assertEqual(Revision.objects.get().data, self.snapshot(-1))

    def test_it_can_be_taken_back(self) -> None:
        self.migrate(None)
        Setting.objects.create(key="max_daily_minutes", value=-1)
        DayBudget.objects.create(date=date(2026, 12, 7), minutes=None)
        DayBudget.objects.create(date=date(2026, 12, 8), minutes=60)

        old = self.migrate("0031_plain_hints")

        self.assertEqual(old.get_model("planner", "Setting").objects.get().value, 0)
        self.assertEqual(old.get_model("planner", "DayBudget").objects.get().minutes, 60)


class MaximumRestTests(TransactionTestCase):
    """The minutes of an activity that counted towards rest are the longest rest itself, and no plan changes."""

    BEFORE, AFTER = "0033_planner_ui_copy", "0034_max_rest"
    # the settings before, and after
    CASES: tuple[tuple[dict[str, int], dict[str, int]], ...] = (
        ({}, {}),
        ({"full_block_minutes": 60}, {"max_rest_minutes": 15}),
        ({"full_block_minutes": 100}, {"max_rest_minutes": 25}),
        ({"rest_minutes_per_hour": 30}, {"rest_minutes_per_hour": 30, "max_rest_minutes": 60}),
        ({"rest_minutes_per_hour": 0, "full_block_minutes": 60}, {"rest_minutes_per_hour": 0}),
    )

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(self.migrate, None)

    def migrate(self, name: str | None) -> Any:
        executor = MigrationExecutor(connection)
        target = [("planner", name)] if name else executor.loader.graph.leaf_nodes()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def rows(self, values: dict[str, int]) -> list[dict[str, Any]]:
        return [
            {"model": "planner.setting", "pk": pk, "fields": {"key": key, "value": value}}
            for pk, (key, value) in enumerate(values.items(), start=1)
        ]

    def values(self, rows: list[dict[str, Any]]) -> dict[str, int]:
        self.assertEqual(len({row["pk"] for row in rows}), len(rows))
        return {row["fields"]["key"]: row["fields"]["value"] for row in rows}

    def test_rest_stays_as_long_as_it_was_also_in_what_undo_restores(self) -> None:
        for before, after in self.CASES:
            with self.subTest(before):
                old = self.migrate(self.BEFORE)
                setting, revision = old.get_model("planner", "Setting"), old.get_model("planner", "Revision")
                setting.objects.all().delete()
                revision.objects.all().delete()
                setting.objects.bulk_create(setting(key=key, value=value) for key, value in before.items())
                named, unnamed = {"Setting": self.rows(before)}, [[], [], [], [], self.rows(before), [], []]
                revision.objects.create(label="named", data=json.dumps(named))
                revision.objects.create(label="older", data=json.dumps(unnamed))

                self.migrate(self.AFTER)

                self.assertEqual(dict(Setting.objects.values_list("key", "value")), after)
                self.assertEqual(self.values(json.loads(Revision.objects.get(label="named").data)["Setting"]), after)
                self.assertEqual(self.values(json.loads(Revision.objects.get(label="older").data)[4]), after)

    def test_it_can_be_taken_back(self) -> None:
        self.migrate(self.AFTER)
        Setting.objects.create(key="max_rest_minutes", value=15)

        old = self.migrate(self.BEFORE)

        stored = old.get_model("planner", "Setting").objects.values_list("key", "value")
        self.assertEqual(dict(stored), {"full_block_minutes": 60})
