from datetime import timedelta
from typing import Any

from django.contrib import admin, messages
from django.contrib.admin.options import ActionLocation
from django.contrib.admin.utils import unquote
from django.db.models import Count, Min, QuerySet
from django.http import HttpRequest, HttpResponse
from django.tasks import TaskResult, TaskResultStatus
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import SafeString
from django.utils.text import Truncator
from django_tasks_db import admin as _registered_first  # noqa: F401  # the results page replaced here
from django_tasks_db.models import DBTaskResult

from webapp.admin_panel.site import PanelAdmin, Summary
from webapp.background import schedules, title_of

from . import scheduling
from .display import STATUSES, age, result_line, status_word, when
from .models import ScheduledTask
from .worker import stopped

LATE = timedelta(minutes=2)  # the worker looks at the schedules every 30 seconds: later than this is overdue
RESULT_LENGTH = 100  # how much of a result the list of runs shows


def run_url(run_id: object) -> str:
    return reverse("admin:django_tasks_database_dbtaskresult_change", args=[run_id])


def runs_url(status: TaskResultStatus) -> str:
    return f"{reverse('admin:django_tasks_database_dbtaskresult_changelist')}?status__exact={status.value}"


@admin.register(ScheduledTask)
class ScheduledTaskAdmin(PanelAdmin):
    """When each task runs is yours to change; which tasks there are is code, so none are added or deleted here. Every
    run is listed by `TaskRunAdmin`."""

    tab = "schedules"
    noun = "scheduled task"
    intro = "What runs by itself, and when. Select tasks to queue them now; failed ones are on top."

    list_display = ["title", "status", "last_run", "next", "schedule", "switch"]
    fields = ["what", "enabled", "every_minutes", "daily_at", "next", "status", "last_run", "result"]
    readonly_fields = ["what", "next", "status", "last_run", "result"]
    actions = ["queue_now"]

    def summary(self) -> Summary:
        tasks = ScheduledTask.objects.all()
        off = sum(not task.enabled for task in tasks)
        problem = stopped(timezone.now()) or ""
        return Summary(
            f"{len(tasks)} tasks" + (f", {off} switched off" if off else ""),
            problem,
            runs_url(TaskResultStatus.READY) if problem else "",
        )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: ScheduledTask | None = None) -> bool:
        return False

    def get_changelist_instance(self, request: HttpRequest) -> Any:
        changelist = super().get_changelist_instance(request)
        results = scheduling.last_results(changelist.result_list)
        worker_stopped = self._stopped(request) is not None
        for row in changelist.result_list:  # on the rows: this object is shared by every request
            row.last_result_loaded = results[row.pk]
            row.worker_stopped = worker_stopped
            row.listed = True

        def rank(row: ScheduledTask) -> tuple[bool, str]:  # failed first; both are only known in Python
            result = results[row.pk]
            return result is None or result.status != TaskResultStatus.FAILED, str(row).lower()

        changelist.result_list = sorted(changelist.result_list, key=rank)  # (a handful: never a second page)
        return changelist

    def changelist_view(self, request: HttpRequest, extra_context: dict[str, Any] | None = None) -> HttpResponse:
        problem = self._stopped(request) if request.method == "GET" else None
        if problem:
            messages.warning(request, problem)
        return super().changelist_view(request, extra_context)

    def _stopped(self, request: HttpRequest) -> str | None:
        """`worker.stopped`, asked once per request."""
        if not hasattr(request, "worker_stopped"):
            setattr(request, "worker_stopped", stopped(timezone.now()))  # noqa: B010
        found: str | None = getattr(request, "worker_stopped")  # noqa: B009
        return found

    def change_view(
        self, request: HttpRequest, object_id: str, form_url: str = "", extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        row = self.get_object(request, unquote(object_id))
        context = {"title": str(row), "subtitle": None} if row else {}
        return super().change_view(request, object_id, form_url, {**context, **(extra_context or {})})

    def get_action_choices(
        self,
        request: HttpRequest,
        default_choices: Any = None,
        action_location: ActionLocation = ActionLocation.CHANGE_LIST,
    ) -> list[Any]:
        """On a task's own page the action names it."""
        choices = list(super().get_action_choices(request, default_choices, action_location))
        if action_location != ActionLocation.CHANGE_FORM or request.resolver_match is None:
            return choices
        row = self.get_object(request, unquote(request.resolver_match.kwargs["object_id"]))
        return [(value, f"Queue “{row}”" if value == "queue_now" else label) for value, label in choices]

    @admin.action(
        description="Queue now",
        permissions=["change"],
        location=[ActionLocation.CHANGE_LIST, ActionLocation.CHANGE_FORM],
    )
    def queue_now(self, request: HttpRequest, queryset: QuerySet[ScheduledTask]) -> None:
        down = stopped(timezone.now()) is not None
        for row in queryset:
            if row.name not in schedules():
                messages.warning(request, f"No longer in the code: {row}.")
            elif not scheduling.enqueue(row):
                messages.warning(request, f"Already waiting or running: {row}.")
            elif down:
                messages.warning(request, f"Queued: {row}. It waits: the worker is stopped or busy.")
            else:
                messages.success(request, f"Queued: {row}.")

    def _result(self, row: ScheduledTask) -> TaskResult[..., object] | None:
        """Its last run: loaded with the list, else looked up once."""
        if not hasattr(row, "last_result_loaded"):
            setattr(row, "last_result_loaded", scheduling.last_result(row))  # noqa: B010
        found: TaskResult[..., object] | None = getattr(row, "last_result_loaded")  # noqa: B009
        return found

    @admin.display(description="task")
    def title(self, row: ScheduledTask) -> str:
        return str(row)

    @admin.display(description="what it does")
    def what(self, row: ScheduledTask) -> str:
        schedule = schedules().get(row.name)
        return schedule.description if schedule else "no longer in the code"

    @admin.display(description="schedule")
    def schedule(self, row: ScheduledTask) -> str:
        return f"every {row.every_minutes} min" if row.every_minutes else f"daily at {row.daily_at:%H:%M}"

    @admin.display(description="on/off")
    def switch(self, row: ScheduledTask) -> str:
        return "On" if row.enabled else "Off"

    @admin.display(description="status")
    def status(self, row: ScheduledTask) -> str:
        result = self._result(row)
        if result is not None:
            return status_word(result.status)
        return "Never run" if row.last_enqueued_at is None else "–"

    @admin.display(description="last run")
    def last_run(self, row: ScheduledTask) -> str | SafeString:
        if row.last_enqueued_at is None:
            return "–"
        at = when(row.last_enqueued_at, year=not hasattr(row, "listed"))
        result = self._result(row)
        return at if result is None else format_html('<a href="{}">{}</a>', run_url(result.id), at)

    @admin.display(description="result")
    def result(self, row: ScheduledTask) -> str:
        result = self._result(row)
        if result is None or not result.is_finished:
            return "–"
        if result.status == TaskResultStatus.FAILED:
            return result_line(None, result.errors[-1].traceback) if result.errors else "–"
        return result_line(result.return_value, "")

    @admin.display(description="next run")
    def next(self, row: ScheduledTask) -> str:
        # a form that was refused is drawn from the row with what was posted, which may not be a schedule
        if (row.every_minutes is None) == (row.daily_at is None) or row.every_minutes == 0:
            return "–"
        now = timezone.now()
        result = self._result(row)
        if result is not None and result.status == TaskResultStatus.RUNNING:
            return "running"
        if result is not None and result.status == TaskResultStatus.READY and result.enqueued_at is not None:
            return f"waiting for {age(result.enqueued_at, now)}"
        due = row.next_run(now)
        if due is None:
            return "off"
        if due > now:
            return when(due, year=not hasattr(row, "listed"))
        down = getattr(row, "worker_stopped", None)
        if down is None:
            down = stopped(now) is not None
        if row.last_enqueued_at is None:
            return "overdue" if down else "within a minute"
        if down or now - due > LATE:
            return f"overdue since {when(due, year=not hasattr(row, 'listed'))}"
        return "within a minute"


admin.site.unregister(DBTaskResult)


class StatusFilter(admin.SimpleListFilter):
    title = "status"
    parameter_name = "status__exact"

    def lookups(self, request: HttpRequest, model_admin: Any) -> list[tuple[str, str]]:
        return [(status.value, word) for status, word in STATUSES.items()]

    def queryset(self, request: HttpRequest, queryset: QuerySet[Any]) -> QuerySet[Any]:
        return queryset.filter(status=self.value()) if self.value() else queryset


@admin.register(DBTaskResult)
class TaskRunAdmin(PanelAdmin):
    """How every run went, scheduled or started by somebody; `prune_results` deletes the finished ones once they are
    over a week old."""

    tab = "task runs"
    noun = "task run"
    intro = "What the worker did and what waits for it. A daily clean-up deletes runs finished more than a week ago."

    list_display = ["task_title", "state", "queued", "took", "short_result"]
    list_filter = [StatusFilter]
    list_per_page = 50
    ordering = ["-enqueued_at"]
    fields = ["state", "schedule", "queued_at", "started", "finished", "took", "result", "details"]
    readonly_fields = ["state", "schedule", "queued_at", "started", "finished", "took", "result", "details"]

    def summary(self) -> Summary:
        runs = DBTaskResult.objects
        failed = runs.failed().count()
        queue = runs.ready().aggregate(waiting=Count("pk"), oldest=Min("enqueued_at"))
        text = f"{runs.count()} kept"
        if queue["oldest"] is not None:
            text += f", {queue['waiting']} waiting (oldest for {age(queue['oldest'], timezone.now())})"
        return Summary(
            text,
            f"{failed} failed" if failed else "",
            runs_url(TaskResultStatus.FAILED) if failed else "",
        )

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def change_view(
        self, request: HttpRequest, object_id: str, form_url: str = "", extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        run = self.get_object(request, unquote(object_id))
        context: dict[str, Any] = {}
        if run is not None:  # else Django's subtitle is the run's id
            context = {"title": f"{title_of(run.task_name)}, {when(run.enqueued_at, year=True)}", "subtitle": None}
        return super().change_view(request, object_id, form_url, {**context, **(extra_context or {})})

    @admin.display(description="task")
    def task_title(self, run: DBTaskResult[..., Any]) -> str:
        return title_of(run.task_name)

    @admin.display(description="status", ordering="status")
    def state(self, run: DBTaskResult[..., Any]) -> str:
        return status_word(run.status)

    @admin.display(description="schedule")
    def schedule(self, run: DBTaskResult[..., Any]) -> str | SafeString:
        """Where its task can be queued again: a run itself can't be, it may have stopped halfway."""
        row = ScheduledTask.objects.filter(name=run.task_name).first()
        if row is None:
            return "–"
        return format_html('<a href="{}">{}</a>', reverse("admin:tasks_scheduledtask_change", args=[row.pk]), row)

    @admin.display(description="queued", ordering="enqueued_at")
    def queued(self, run: DBTaskResult[..., Any]) -> str:
        return when(run.enqueued_at)

    @admin.display(description="queued")
    def queued_at(self, run: DBTaskResult[..., Any]) -> str:
        return when(run.enqueued_at, year=True)

    @admin.display(description="started")
    def started(self, run: DBTaskResult[..., Any]) -> str:
        return "–" if run.started_at is None else when(run.started_at, year=True)

    @admin.display(description="finished")
    def finished(self, run: DBTaskResult[..., Any]) -> str:
        return "–" if run.finished_at is None else when(run.finished_at, year=True)

    @admin.display(description="took")
    def took(self, run: DBTaskResult[..., Any]) -> str:
        if run.started_at is None or run.finished_at is None:
            return "–"
        seconds = (run.finished_at - run.started_at).total_seconds()
        return f"{seconds:.1f} s" if seconds < 60 else f"{seconds / 60:.0f} min"

    @admin.display(description="result")
    def result(self, run: DBTaskResult[..., Any]) -> str:
        return result_line(run.return_value, run.traceback)

    @admin.display(description="result")
    def short_result(self, run: DBTaskResult[..., Any]) -> str:
        return Truncator(self.result(run)).chars(RESULT_LENGTH)

    @admin.display(description="traceback")
    def details(self, run: DBTaskResult[..., Any]) -> str:
        return format_html("<pre>{}</pre>", run.traceback) if run.traceback else "–"
