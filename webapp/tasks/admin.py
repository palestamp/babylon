from typing import Any

from django.contrib import admin, messages
from django.contrib.admin.options import ActionLocation
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from django.utils.html import format_html
from django_tasks_db import admin as _registered_first  # noqa: F401  # the results page replaced here
from django_tasks_db.models import DBTaskResult

from webapp.admin_panel.site import PanelAdmin, Summary
from webapp.background import schedules

from . import scheduling
from .models import ScheduledTask
from .worker import stopped


@admin.register(ScheduledTask)
class ScheduledTaskAdmin(PanelAdmin):
    """When each task runs is yours to change; which tasks there are is code, so none are added or deleted here. Every
    run is listed by `TaskRunAdmin`."""

    tab = "schedules"
    noun = "scheduled task"
    intro = "What runs by itself, and when. Select tasks to run them now."

    list_display = ["name", "what", "enabled", "schedule", "last_enqueued_at", "last_run", "next"]
    fields = ["what", "enabled", "every_minutes", "daily_at", "next", "last_enqueued_at", "last_run"]
    readonly_fields = ["what", "next", "last_enqueued_at", "last_run"]
    actions = ["run_now"]

    def summary(self) -> Summary:
        tasks = ScheduledTask.objects.all()
        off = sum(not task.enabled for task in tasks)
        return Summary(f"{len(tasks)} tasks" + (f", {off} switched off" if off else ""), stopped(timezone.now()) or "")

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: ScheduledTask | None = None) -> bool:
        return False

    def changelist_view(self, request: HttpRequest, extra_context: dict[str, Any] | None = None) -> HttpResponse:
        problem = stopped(timezone.now()) if request.method == "GET" else None
        if problem:
            messages.warning(request, problem)
        return super().changelist_view(request, extra_context)

    @admin.action(
        description="Run now",
        permissions=["change"],
        location=[ActionLocation.CHANGE_LIST, ActionLocation.CHANGE_FORM],
    )
    def run_now(self, request: HttpRequest, queryset: QuerySet[ScheduledTask]) -> None:
        for row in queryset:
            if scheduling.enqueue(row):
                messages.success(request, f"Enqueued: {row.name}.")
            else:
                messages.warning(request, f"Already waiting or running: {row.name}.")

    @admin.display(description="what it does")
    def what(self, row: ScheduledTask) -> str:
        schedule = schedules().get(row.name)
        return schedule.description if schedule else "no longer in the code"

    @admin.display(description="schedule")
    def schedule(self, row: ScheduledTask) -> str:
        return f"every {row.every_minutes} min" if row.every_minutes else f"daily at {row.daily_at:%H:%M}"

    def get_changelist_instance(self, request: HttpRequest) -> Any:
        changelist = super().get_changelist_instance(request)
        results = scheduling.last_results(changelist.result_list)
        for row in changelist.result_list:
            row.last_result_loaded = results[row.pk]  # on the row: this object is shared by every request
        return changelist

    @admin.display(description="last run")
    def last_run(self, row: ScheduledTask) -> str:
        if hasattr(row, "last_result_loaded"):
            return scheduling.summary(row.last_result_loaded)
        return scheduling.summary(scheduling.last_result(row))

    @admin.display(description="next run")
    def next(self, row: ScheduledTask) -> str:
        # a form that was refused is drawn from the row with what was posted, which may not be a schedule
        if (row.every_minutes is None) == (row.daily_at is None) or row.every_minutes == 0:
            return "–"
        now = timezone.now()
        due = row.next_run(now)
        if due is None:
            return "off"
        return "within a minute" if due <= now else f"{timezone.localtime(due):%a %-d %b %H:%M}"


admin.site.unregister(DBTaskResult)


@admin.register(DBTaskResult)
class TaskRunAdmin(PanelAdmin):
    """How every run went, scheduled or started by somebody; `prune_results` deletes the finished ones once they are
    over a week old."""

    tab = "task runs"
    noun = "task run"
    intro = "What the worker did and what waits for it. A daily clean-up deletes runs finished more than a week ago."

    list_display = ["task_name", "status", "enqueued_at", "took", "result"]
    list_filter = ["status"]
    list_per_page = 50
    ordering = ["-enqueued_at"]
    readonly_fields = ["task_name", "status", "enqueued_at", "started_at", "finished_at", "took", "result", "details"]
    fields = ["task_name", "status", "enqueued_at", "started_at", "finished_at", "took", "result", "details"]

    def summary(self) -> Summary:
        runs = DBTaskResult.objects
        failed = runs.failed().count()
        waiting = runs.ready().count()
        return Summary(
            f"{runs.count()} kept" + (f", {waiting} waiting" if waiting else ""),
            f"{failed} failed" if failed else "",
        )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    @admin.display(description="task")
    def task_name(self, run: DBTaskResult[..., Any]) -> str:
        return str(run.task_name)

    @admin.display(description="took")
    def took(self, run: DBTaskResult[..., Any]) -> str:
        if run.started_at is None or run.finished_at is None:
            return "–"
        seconds = (run.finished_at - run.started_at).total_seconds()
        return f"{seconds:.1f} s" if seconds < 60 else f"{seconds / 60:.0f} min"

    @admin.display(description="result")
    def result(self, run: DBTaskResult[..., Any]) -> str:
        """What it returned, or the last line of its traceback."""
        lines = run.traceback.strip().splitlines()
        if lines:
            return str(lines[-1])
        return "–" if run.return_value is None else str(run.return_value)

    @admin.display(description="traceback")
    def details(self, run: DBTaskResult[..., Any]) -> str:
        return format_html("<pre>{}</pre>", run.traceback) if run.traceback else "–"
