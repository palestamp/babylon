"""What the AI estimates of meals cost, training's only part of the admin. The meals themselves are private."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import User
from django.db.models import Count, Exists, OuterRef, Q, QuerySet, Subquery, Sum
from django.db.models.functions import TruncDate
from django.http import HttpRequest, HttpResponse
from django.template.response import TemplateResponse
from django.utils import timezone

from webapp.admin_panel.site import PanelAdmin, Summary

from .models import MealEstimate
from .services.meals import STUCK_AFTER, awaited, day_start, overdue, stuck, used_today

DAYS = 30


def dollars(amount: Decimal | None) -> str:
    return "–" if amount is None else f"${amount:.4f}"


def since() -> datetime:
    """The start of the `DAYS` days that end today."""
    return day_start(timezone.localdate() - timedelta(days=DAYS - 1))


def by_day(estimates: QuerySet[MealEstimate]) -> tuple[list[dict[str, Any]], str]:
    """The days of `estimates`, newest first, and all of them in one line. A cost nobody reported is unknown, not 0."""
    days = list(
        estimates.annotate(day=TruncDate("requested_at"))
        .values("day")
        .annotate(
            estimates=Count("pk"),
            meals=Count("meal", distinct=True),
            unlinked=Count("pk", filter=Q(meal=None)),
            unknown=Count("pk", filter=Q(cost=None)),
            spent=Sum("cost"),
        )
        .order_by("-day")
    )
    known = [row["spent"] for row in days if row["spent"] is not None]
    count, unknown = sum(row["estimates"] for row in days), sum(row["unknown"] for row in days)
    line = f"{dollars(sum(known, Decimal(0)) if known else None)} known, {count} estimate{'' if count == 1 else 's'}"
    if unknown:
        line += f", {unknown} without a cost"
    return [{**row, "spent": dollars(row["spent"])} for row in days], line


class StuckFilter(admin.SimpleListFilter):
    title = f"waiting over {STUCK_AFTER.seconds // 60} min"
    parameter_name = "stuck"

    def lookups(self, request: HttpRequest, model_admin: Any) -> list[tuple[str, str]]:
        return [("awaited", "meal still waits"), ("replaced", "replaced")]

    def queryset(self, request: HttpRequest, queryset: QuerySet[Any]) -> QuerySet[Any]:
        if self.value() is None:
            return queryset
        old = queryset.filter(overdue(timezone.now()))
        mine = MealEstimate.objects.filter(awaited()).values("pk")
        return old.filter(pk__in=mine) if self.value() == "awaited" else old.exclude(pk__in=mine)


@admin.register(MealEstimate)
class MealEstimateAdmin(PanelAdmin):
    tab = "AI spending"
    noun = "estimate"
    intro = (
        "Every AI estimate of a meal and what it cost, worked out from its tokens, the length of a spoken note and the "
        "prices in the settings. "
        "A dash: the provider reported no usage. The library's AI features are not counted."
    )
    change_list_template = "training/admin/spending.html"

    list_display = [
        "requested_at",
        "spent",
        "user",
        "meal_number",
        "state",
        "model",
        "input_tokens",
        "output_tokens",
        "speech",
    ]
    list_display_links = None
    list_filter = ["user", "outcome", StuckFilter]
    list_select_related = ["user"]
    list_per_page = 50
    date_hierarchy = "requested_at"
    ordering = ["-requested_at"]

    def summary(self) -> Summary:
        today = MealEstimate.objects.filter(requested_at__gte=day_start(timezone.localdate()))
        month = MealEstimate.objects.filter(requested_at__gte=since()).aggregate(spent=Sum("cost"))["spent"]
        waiting = stuck(timezone.now()).count()
        return Summary(
            f"{today.count()} estimates today, {dollars(month or Decimal(0))} in {DAYS} days",
            f"{waiting} waiting over {STUCK_AFTER.seconds // 60} min" if waiting else "",
        )

    def get_queryset(self, request: HttpRequest) -> QuerySet[MealEstimate]:
        same_meal = MealEstimate.objects.filter(meal=OuterRef("meal")).order_by().values("meal")
        meal_cost = Subquery(same_meal.annotate(total=Sum("cost")).values("total"))
        still = Exists(MealEstimate.objects.filter(awaited(), pk=OuterRef("pk")))
        rows: QuerySet[MealEstimate] = super().get_queryset(request).annotate(meal_cost=meal_cost, still_awaited=still)
        return rows

    def changelist_view(self, request: HttpRequest, extra_context: dict[str, Any] | None = None) -> HttpResponse:
        response = super().changelist_view(request, extra_context)
        if not isinstance(response, TemplateResponse) or "cl" not in (response.context_data or {}):
            return response  # (an unreadable filter redirects)
        assert response.context_data is not None
        # what the list shows, all its pages; the last `DAYS` days unless a date was picked
        estimates = MealEstimate.objects.filter(pk__in=response.context_data["cl"].queryset.values("pk"))
        dated = any(key.startswith("requested_at__") for key in request.GET)
        days, total = by_day(estimates if dated else estimates.filter(requested_at__gte=since()))
        period = "the chosen dates" if dated else f"the last {DAYS} days"
        response.context_data.update(by_day=days, total=total, period=period, allowance=self.allowance(request))
        return response

    def allowance(self, request: HttpRequest) -> str:
        """Today's use of the daily limit by the person the list is filtered to."""
        pk = request.GET.get("user__id__exact", "")
        person = User.objects.filter(pk=pk).first() if pk.isdigit() else None
        if person is None:
            return ""
        return f"{person.username}, today: {used_today(person)} of {settings.AI_MEAL_DAILY_LIMIT} used"

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: MealEstimate | None = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: MealEstimate | None = None) -> bool:
        return False

    @admin.display(description="meal (all its estimates)")
    def meal_number(self, row: MealEstimate) -> str:
        return f"#{row.meal_id} ({dollars(getattr(row, 'meal_cost', None))})" if row.meal_id else "deleted"

    @admin.display(description="outcome", ordering="outcome")
    def state(self, row: MealEstimate) -> str:
        if row.outcome != "waiting" or timezone.now() - row.requested_at < STUCK_AFTER:
            return row.outcome
        if getattr(row, "still_awaited", False):
            return f"waiting over {STUCK_AFTER.seconds // 60} min"
        return "waiting, replaced"

    @admin.display(description="cost", ordering="cost")
    def spent(self, row: MealEstimate) -> str:
        return dollars(row.cost)

    @admin.display(description="speech", ordering="speech_seconds")
    def speech(self, row: MealEstimate) -> str:
        return "–" if row.speech_seconds is None else f"{row.speech_seconds:.0f} s"
