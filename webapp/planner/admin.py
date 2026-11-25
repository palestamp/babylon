from collections.abc import Sequence
from typing import Any

from django.contrib import admin
from django.db.models import Model, QuerySet
from django.forms import ModelForm
from django.http import HttpRequest

from .models import Series, Skip, Step
from .services.scheduler import replan


class ReplanAdminMixin(admin.ModelAdmin):
    """Re-place everything after any change made here (the scheduler is the one place that knows the rules)."""

    def save_related(self, request: HttpRequest, form: ModelForm[Any], formsets: Sequence[Any], change: bool) -> None:
        super().save_related(request, form, formsets, change)
        replan()

    def delete_model(self, request: HttpRequest, obj: Model) -> None:
        super().delete_model(request, obj)
        replan()

    def delete_queryset(self, request: HttpRequest, queryset: QuerySet[Any]) -> None:
        super().delete_queryset(request, queryset)
        replan()


class StepInline(admin.TabularInline):
    model = Step
    extra = 0
    fields = ["position", "title", "description", "duration_minutes", "pinned_not_before", "done_at", "start", "end"]
    readonly_fields = ["start", "end"]


class SkipInline(admin.TabularInline):
    model = Skip
    extra = 0


@admin.register(Series)
class SeriesAdmin(ReplanAdminMixin):
    list_display = ["title", "kind", "priority"]
    list_filter = ["kind"]
    inlines = [StepInline, SkipInline]


@admin.register(Step)
class StepAdmin(ReplanAdminMixin):
    list_display = ["title", "series", "position", "start", "done_at"]
    list_filter = ["series"]
    readonly_fields = ["start", "end", "unplaceable"]


@admin.register(Skip)
class SkipAdmin(ReplanAdminMixin):
    list_display = ["series", "original_start"]
