from datetime import date, datetime, timedelta, timezone

from django.http import HttpRequest, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from tracker.forms import ActivityForm
from tracker.models import Activity, LogRecord, NONE_ACTIVITY_NAME


def _compute_totals(start_dt: datetime, end_dt: datetime) -> dict[str, timedelta]:
    """Return total time per activity name within [start_dt, end_dt], excluding 'None'."""
    # Fetch all records that could overlap the window: records up to end_dt
    records = list(
        LogRecord.objects.filter(start_time__lt=end_dt)
        .order_by("start_time")
        .select_related("activity")
    )

    totals: dict[str, timedelta] = {}
    for i, record in enumerate(records):
        next_start = records[i + 1].start_time if i + 1 < len(records) else end_dt
        # Clamp to [start_dt, end_dt]
        seg_start = max(record.start_time, start_dt)
        seg_end = min(next_start, end_dt)
        if seg_end <= seg_start:
            continue
        if record.activity.name == NONE_ACTIVITY_NAME:
            continue
        name = record.activity.name
        totals[name] = totals.get(name, timedelta()) + (seg_end - seg_start)

    return totals


def _format_duration(td: timedelta) -> str:
    total_minutes = int(td.total_seconds()) // 60
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours}h {minutes:02d}m"


def activity_list(request: HttpRequest):
    activities = Activity.objects.exclude(name=NONE_ACTIVITY_NAME)
    latest = LogRecord.objects.order_by("-start_time").select_related("activity").first()
    active_activity_id = None
    if latest and latest.activity.name != NONE_ACTIVITY_NAME:
        active_activity_id = latest.activity_id
    return render(request, "tracker/activity_list.html", {
        "activities": activities,
        "active_activity_id": active_activity_id,
    })


@require_http_methods(["POST"])
def activity_log(request: HttpRequest, activity_id: int):
    latest = LogRecord.objects.order_by("-start_time").select_related("activity").first()
    currently_active_id = None
    if latest and latest.activity.name != NONE_ACTIVITY_NAME:
        currently_active_id = latest.activity_id

    if activity_id == currently_active_id:
        target = Activity.get_none()
    else:
        target = Activity.objects.get(pk=activity_id)

    LogRecord.objects.create(activity=target)
    return HttpResponseRedirect(reverse("tracker:activity_list"))


def stats(request: HttpRequest):
    now = datetime.now(tz=timezone.utc)
    today = now.date()

    today_start = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
    today_totals_raw = _compute_totals(today_start, now)
    today_totals = {name: _format_duration(td) for name, td in sorted(today_totals_raw.items())}

    # Current week Mon–Sun
    monday = today - timedelta(days=today.weekday())
    week_days = []
    for i in range(7):
        day = monday + timedelta(days=i)
        day_start = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        day_end = min(day_start + timedelta(days=1), now)
        if day_end <= day_start:
            totals = {}
        else:
            totals_raw = _compute_totals(day_start, day_end)
            totals = {name: _format_duration(td) for name, td in sorted(totals_raw.items())}
        week_days.append({"date": day, "totals": totals})

    # Build table rows: each row is [activity_name, day0_str, day1_str, ...]
    all_activity_names = sorted({name for d in week_days for name in d["totals"]})
    week_table_rows = [
        [name] + [d["totals"].get(name, "") for d in week_days]
        for name in all_activity_names
    ]
    week_day_headers = [d["date"] for d in week_days]

    return render(request, "tracker/stats.html", {
        "today_totals": today_totals,
        "week_day_headers": week_day_headers,
        "week_table_rows": week_table_rows,
    })


@require_http_methods(["GET", "POST"])
def activity_add(request: HttpRequest):
    if request.method == "POST":
        form = ActivityForm(request.POST)
        if form.is_valid():
            Activity.objects.create(name=form.cleaned_data["name"])
            return HttpResponseRedirect(reverse("tracker:activity_add"))
    else:
        form = ActivityForm()

    return render(request, "tracker/activity_form.html", {"form": form})
