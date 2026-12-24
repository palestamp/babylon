"""Copy everything from the database of the separate Herodotus app, which this app replaces: `manage.py import_herodotus
herodotus.sqlite3`. Rows are copied as they are, ids and timestamps included (the canvas opened first is the one whose
searches changed last). Can go once the old app is retired."""

import sqlite3
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Model

from herodotus.models import Canvas, CanvasSavedSearch, Event, EventCanvasOption, SavedSearch

MODELS: tuple[type[Model], ...] = (Canvas, Event, SavedSearch, CanvasSavedSearch, EventCanvasOption)


def columns(model: type[Model]) -> str:
    return ", ".join(connection.ops.quote_name(str(field.column)) for field in model._meta.concrete_fields)


def read(source: sqlite3.Connection, model: type[Model]) -> list[tuple[Any, ...]]:
    return source.execute(f"SELECT {columns(model)} FROM {model._meta.db_table} ORDER BY id").fetchall()  # noqa: S608


class Command(BaseCommand):
    help = "Copy all data from the database of the separate Herodotus app"

    def add_arguments(self, parser: ArgumentParser) -> None:
        parser.add_argument("database", type=Path, help="a copy of the old app's db.sqlite3 (only read)")
        parser.add_argument("--replace", action="store_true", help="first delete what Herodotus holds here")

    def handle(self, *args: Any, **options: Any) -> None:
        database: Path = options["database"]
        if not database.is_file():
            raise CommandError(f"no such file: {database}")
        try:
            with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as source:
                rows = {model: read(source, model) for model in MODELS}
        except sqlite3.DatabaseError as error:
            raise CommandError(f"not a Herodotus database: {error}") from error

        type_at = [field.name for field in Event._meta.concrete_fields].index("event_type")
        unknown = {row[type_at] for row in rows[Event]} - {choice for choice, _ in Event.EVENT_TYPE_CHOICES}
        if unknown:
            raise CommandError(f"unknown event types {sorted(unknown)}: update the old app first, which converts them")

        with transaction.atomic():
            held = {model: count for model in MODELS if (count := model._default_manager.count())}
            if held and not options["replace"]:
                what = ", ".join(f"{count} {model._meta.verbose_name}" for model, count in held.items())
                raise CommandError(f"Herodotus already holds data here ({what}); --replace deletes it first")
            for model in reversed(MODELS):
                model._default_manager.all().delete()
            with connection.cursor() as cursor:
                for model, copied in rows.items():
                    values = ", ".join(["%s"] * len(model._meta.concrete_fields))
                    cursor.executemany(
                        f"INSERT INTO {model._meta.db_table} ({columns(model)}) VALUES ({values})",  # noqa: S608
                        copied,
                    )
            connection.check_constraints()
        for model, copied in rows.items():
            self.stdout.write(f"{len(copied):>6} {model._meta.verbose_name}")
