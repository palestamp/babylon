from typing import Any

from django.contrib import admin, messages
from django.db.models import QuerySet
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from webapp.scheduled_tasks import scheduled_tasks

from .models import ScheduledJob
from .runner import stopped


@admin.register(ScheduledJob)
class ScheduledJobAdmin(admin.ModelAdmin):
    """When each job runs is yours to change; which jobs there are is code, so none are added or deleted here."""

    list_display = ["name", "what", "enabled", "schedule", "last_started", "last_status", "outcome", "next"]
    fields = ["what", "enabled", "every_minutes", "daily_at", "next", "last_started", "last_finished"]
    fields += ["last_status", "last_output"]
    readonly_fields = ["what", "next", "last_started", "last_finished", "last_status", "last_output"]
    actions = ["run_now"]

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: ScheduledJob | None = None) -> bool:
        return False

    def changelist_view(self, request: HttpRequest, extra_context: dict[str, Any] | None = None) -> HttpResponse:
        problem = stopped(timezone.now()) if request.method == "GET" else None
        if problem:
            messages.warning(request, problem)
        return super().changelist_view(request, extra_context)

    @admin.action(description="Run now", permissions=["change"])
    def run_now(self, request: HttpRequest, queryset: QuerySet[ScheduledJob]) -> None:
        """Only asks: the scheduler runs it on its next round, not this request."""
        count = queryset.update(run_requested_at=timezone.now())
        messages.success(request, f"{count} job(s) will run within a minute.")

    @admin.display(description="what it does")
    def what(self, job: ScheduledJob) -> str:
        scheduled = scheduled_tasks().get(job.name)
        return scheduled.description if scheduled else "no longer in the code"

    @admin.display(description="schedule")
    def schedule(self, job: ScheduledJob) -> str:
        return f"every {job.every_minutes} min" if job.every_minutes else f"daily at {job.daily_at:%H:%M}"

    @admin.display(description="result")
    def outcome(self, job: ScheduledJob) -> str:
        return job.last_output[:100]

    @admin.display(description="next run")
    def next(self, job: ScheduledJob) -> str:
        now = timezone.now()
        due = job.next_run(now)
        if due is None:
            return "off"
        return "within a minute" if due <= now else f"{timezone.localtime(due):%a %-d %b %H:%M}"
