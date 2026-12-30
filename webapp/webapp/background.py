"""Background work is Django tasks: an app defines them with `@task` in `<app>/tasks.py`, anyone calls `.enqueue(...)`,
and one worker process (`manage.py run_worker`) runs them. This module is what the apps share about them: which run on a
schedule. An app lists those in its `tasks.py` as `SCHEDULES`; they are found there, so no app imports another. The code
says what runs and how often at first; the `tasks` app keeps a row for each, where the admin changes when it runs."""

import importlib
import importlib.util
from dataclasses import dataclass, field
from datetime import time
from functools import cache
from typing import Any

from django.apps import apps
from django.tasks import Task


class TaskInterrupted(Exception):
    """The worker stopped while the task was running. It is not run again: nobody knows how far it got."""


@dataclass(frozen=True)
class Schedule:
    """A task without arguments and when it runs at first: every so many minutes, or daily at a local time. What the task
    returns (a short text) is shown in the admin; it fails by raising. It may run late or twice, so it has to be safe to
    repeat."""

    task: Task[..., Any]
    description: str
    title: str = field(kw_only=True)  # its name in the admin
    every_minutes: int | None = None
    daily_at: time | None = None

    def __post_init__(self) -> None:
        if (self.every_minutes is None) == (self.daily_at is None):
            raise ValueError(f"{self.name} needs either every_minutes or daily_at")

    @property
    def name(self) -> str:
        return self.task.name


@cache
def schedules() -> dict[str, Schedule]:
    """Every app's schedules, by the name of their task."""
    found: dict[str, Schedule] = {}
    for config in apps.get_app_configs():
        module = f"{config.name}.tasks"
        if importlib.util.find_spec(module) is None:
            continue
        for schedule in getattr(importlib.import_module(module), "SCHEDULES", ()):
            if schedule.name in found:
                raise ValueError(f"Two scheduled tasks are called {schedule.name}")
            found[schedule.name] = schedule
    return found


def title_of(task_name: str) -> str:
    """What the admin calls a task: its schedule's title, or else the name of its function in words."""
    schedule = schedules().get(task_name)
    return schedule.title if schedule else task_name.replace("_", " ").capitalize()
