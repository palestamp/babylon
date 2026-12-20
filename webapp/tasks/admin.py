from typing import Any

from django.contrib import admin, messages
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from webapp.background import schedules

from . import scheduling
from .models import ScheduledTask
from .worker import stopped


@admin.register(ScheduledTask)
class ScheduledTaskAdmin(admin.ModelAdmin):
    """When each task runs is yours to change; which tasks there are is code, so none are added or deleted here. Every
    run is listed under the task results of `django_tasks_db`."""

    list_display = ["name", "what", "enabled", "schedule", "last_enqueued_at", "last_run", "next"]
    fields = ["what", "enabled", "every_minutes", "daily_at", "next", "last_enqueued_at", "last_run"]
    readonly_fields = ["what", "next", "last_enqueued_at", "last_run"]
    actions = ["run_now"]

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: ScheduledTask | None = None) -> bool:
        return False

    def changelist_view(self, request: HttpRequest, extra_context: dict[str, Any] | None = None) -> HttpResponse:
        problem = stopped(timezone.now()) if request.method == "GET" else None
        if problem:
            messages.warning(request, problem)
        return super().changelist_view(request, extra_context)

    @admin.action(description="Run now", permissions=["change"])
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

    @admin.display(description="last run")
    def last_run(self, row: ScheduledTask) -> str:
        return scheduling.summary(scheduling.last_result(row))

    @admin.display(description="next run")
    def next(self, row: ScheduledTask) -> str:
        now = timezone.now()
        due = row.next_run(now)
        if due is None:
            return "off"
        return "within a minute" if due <= now else f"{timezone.localtime(due):%a %-d %b %H:%M}"
