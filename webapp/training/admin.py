"""What the AI estimates of meals cost, training's only part of the admin. The meals themselves are private."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.contrib import admin
from django.db.models import Count, OuterRef, QuerySet, Subquery, Sum
from django.db.models.functions import TruncDate
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from webapp.admin_panel.site import PanelAdmin, Summary

from .models import MealEstimate

DAYS = 30


def dollars(amount: Decimal | None) -> str:
    return "–" if amount is None else f"${amount:.4f}"


def by_day() -> list[dict[str, Any]]:
    """The last `DAYS` days that had estimates, newest first."""
    since = timezone.localdate() - timedelta(days=DAYS - 1)
    days = (
        MealEstimate.objects.annotate(day=TruncDate("requested_at"))
        .filter(day__gte=since)
        .values("day")
        .annotate(estimates=Count("pk"), meals=Count("meal", distinct=True), spent=Sum("cost"))
        .order_by("-day")
    )
    return [{**row, "spent": dollars(row["spent"])} for row in days]


@admin.register(MealEstimate)
class MealEstimateAdmin(PanelAdmin):
    tab = "AI spending"
    noun = "estimate"
    intro = (
        "Every AI estimate of a meal and what it cost, worked out from its tokens and the prices in the settings. "
        "A dash: the provider reported no usage. The library's AI features are not counted."
    )
    change_list_template = "training/admin/spending.html"

    list_display = ["requested_at", "user", "meal_number", "outcome", "model", "input_tokens", "output_tokens", "spent"]
    list_display_links = None
    list_filter = ["user", "outcome"]
    list_select_related = ["user"]
    list_per_page = 50
    date_hierarchy = "requested_at"
    ordering = ["-requested_at"]

    def summary(self) -> Summary:
        today = MealEstimate.objects.filter(requested_at__date=timezone.localdate())
        since = timezone.localdate() - timedelta(days=DAYS - 1)
        month = MealEstimate.objects.filter(requested_at__date__gte=since).aggregate(spent=Sum("cost"))["spent"]
        return Summary(f"{today.count()} estimates today, {dollars(month or Decimal(0))} in {DAYS} days")

    def get_queryset(self, request: HttpRequest) -> QuerySet[MealEstimate]:
        same_meal = MealEstimate.objects.filter(meal=OuterRef("meal")).order_by().values("meal")
        meal_cost = Subquery(same_meal.annotate(total=Sum("cost")).values("total"))
        rows: QuerySet[MealEstimate] = super().get_queryset(request).annotate(meal_cost=meal_cost)
        return rows

    def changelist_view(self, request: HttpRequest, extra_context: dict[str, Any] | None = None) -> HttpResponse:
        return super().changelist_view(request, {"by_day": by_day(), "days": DAYS, **(extra_context or {})})

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: MealEstimate | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: MealEstimate | None = None) -> bool:
        return False

    @admin.display(description="meal (all its estimates)")
    def meal_number(self, row: MealEstimate) -> str:
        return f"#{row.meal_id} ({dollars(getattr(row, 'meal_cost', None))})" if row.meal_id else "deleted"

    @admin.display(description="cost", ordering="cost")
    def spent(self, row: MealEstimate) -> str:
        return dollars(row.cost)
