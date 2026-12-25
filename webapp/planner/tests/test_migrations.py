"""Migrations that change what you entered."""

import json
from datetime import time
from typing import Any

from django.core import serializers
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from planner.models import Label, LabelTime, Revision, Series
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
