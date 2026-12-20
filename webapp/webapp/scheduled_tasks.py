"""What runs on a schedule. An app lists its scheduled tasks in `<app>/scheduled.py` as `SCHEDULED` (a tuple of
`ScheduledTask`, each around a Django `@task`); they are found there, so no app imports another. The code says what can
run and how often at first; the `scheduler` app keeps a row for each, where the admin changes when it runs."""

import importlib
import importlib.util
from dataclasses import dataclass
from datetime import time
from functools import cache
from typing import Any

from django.apps import apps
from django.tasks import Task


@dataclass(frozen=True)
class ScheduledTask:
    """A task without arguments, with the schedule it starts with: every so many minutes, or daily at a local time. What
    it returns (a short text) is shown in the admin; it fails by raising. It may run twice, or late, so it has to be
    safe to repeat."""

    task: Task[..., Any]
    description: str
    every_minutes: int | None = None
    daily_at: time | None = None

    def __post_init__(self) -> None:
        if (self.every_minutes is None) == (self.daily_at is None):
            raise ValueError(f"{self.name} needs either every_minutes or daily_at")

    @property
    def name(self) -> str:
        return self.task.name


@cache
def scheduled_tasks() -> dict[str, ScheduledTask]:
    """Every app's scheduled tasks, by name."""
    found: dict[str, ScheduledTask] = {}
    for config in apps.get_app_configs():
        module = f"{config.name}.scheduled"
        if importlib.util.find_spec(module) is None:
            continue
        for scheduled in importlib.import_module(module).SCHEDULED:
            if scheduled.name in found:
                raise ValueError(f"Two scheduled tasks are called {scheduled.name}")
            found[scheduled.name] = scheduled
    return found
