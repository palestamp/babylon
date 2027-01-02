from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from urllib.parse import urlsplit

from django.conf import settings as django_settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, render
from django.template.response import TemplateResponse
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.views.decorators.http import require_GET, require_POST
from django_htmx.http import HttpResponseClientRedirect

from . import palette
from .actions import (
    action,
    back,
    changing,
    detail_url,
    next_url,
    posted_int,
    posted_object,
    posted_occurrence,
    refusals,
    refuse,
    reports_changes,
    warn_overlaps,
)
from .dialogs import owner, restore_url, skip_url, week_dialogs
from .forms import (
    EventTimeForm,
    ImportedSeriesForm,
    LabelForm,
    LabelTimeForm,
    MoveStepForm,
    SeriesForm,
    SettingsForm,
    StepAboutForm,
    StepForm,
    WorkHoursForm,
    with_defaults,
)
from .models import (
    DEFAULT_MIN_PART_MINUTES,
    IMPORTED,
    EventTime,
    EventTimeRetime,
    EventTimeSkip,
    Label,
    LabelTime,
    LabelTimeRetime,
    LabelTimeSkip,
    Series,
    SeriesRetime,
    Skip,
    Step,
    StepPart,
)
from .services import config, editing, google_sync, history, priorities, scheduler, work_calendar
from .services.clouds import DEPTHS, SIZES, clouds
from .services.editing import PlannerError
from .services.label_week import covered, label_week
from .services.overview import (
    LabelRow,
    Standing,
    deleting,
    deleting_series,
    event_time_said,
    label_rows,
    movable_from,
    repeats,
    repeats_at,
    retime_rows,
    standings,
    times_of,
)
from .services.previews import consequences
from .services.weekview import Day, agenda, build_week, monday_of
from .services.windows import (
    at_said,
    day_said,
    deadline_said,
    hours_said,
    last_day,
    lasting,
    on_day,
    own_start,
    span_said,
    start_said,
    timed,
    times_now,
)
from .services.yearview import build_year, month_of
from .solver import NO_TIME_MATCHES, Limits, Placement, day_name, in_minutes
from .step_panel import NO_TIME, Panels, local_iso, misses, url
from .templatetags.planner_colors import series_style

UPCOMING_OCCURRENCES = 10
COUNTED = {"pages", "chapters", "exercises", "questions", "lessons", "words", "videos"}
PARTS = StepPart.objects.select_related("step__series")
EVENT_TIMES = EventTime.objects.select_related("series")
PAPER = "#fdfdfb"  # --paper in planner.css, theme-color in base.html


# --- pages


@login_not_required
def manifest(request: HttpRequest) -> HttpResponse:
    """What a phone needs to put the planner on its Home Screen. Open: browsers fetch it without cookies."""
    start = reverse("planner:week")
    return JsonResponse(
        {
            "name": "Babylon Planner",
            "short_name": "Planner",
            "id": start,
            "start_url": start,
            "scope": "/",  # the login page belongs to the app too
            "display": "standalone",
            "background_color": PAPER,
            "theme_color": PAPER,
            "icons": [
                {"src": static(f"planner/images/icon-{size}.png"), "sizes": f"{size}x{size}", "type": "image/png"}
                for size in (192, 512)
            ],
        },
        content_type="application/manifest+json",
    )


def series_list(request: HttpRequest) -> HttpResponse:
    view = request.GET.get("view")
    if view == "availability":
        return render(request, "planner/series_list.html", {"view": view, "labels": label_rows(timezone.now())})
    if view == "priorities":
        levels = priorities.levels()
        priority_rows = [{"index": i, "series": row} for i, row in enumerate(levels)]
        return render(
            request, "planner/series_list.html", {"view": view, "levels": priority_rows, "levels_end": len(levels)}
        )
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)

    def details(s: Standing) -> list[str]:
        """Why work has no time, and then what is known of what is late."""
        mine = steps[s.series.pk]
        cannot = [step for step in mine if _is_unscheduled(result.placements[step.pk])]
        said = [f"{step.title}: {result.placements[step.pk].reason or NO_TIME}" for step in cannot]
        progress = _progress(s.series, mine, result)
        if cannot and progress["missed"]:  # the status leads with what has no time
            said.append(f"The scheduled work finishes {progress['gap']}.")
        return said + result.notes.get(s.series.pk, [])

    steps: defaultdict[int, list[Step]] = defaultdict(list)
    for step in snapshot.steps:
        steps[step.series_id].append(step)

    overlaps: dict[int, str] = {}  # the next one of each event
    for o in result.occurrences:
        if o.end > now and o.overlaps:
            overlaps.setdefault(o.series.pk, f"{span_said(o.start, o.end)}. {o.why}")

    def row(s: Standing) -> dict[str, object]:
        status = "Overlap" if s.series.pk in overlaps else ""
        if s.series.kind == Series.Kind.CHAIN:
            progress = _progress(s.series, steps[s.series.pk], result)
            if not s.steps:
                status = "No steps"
            elif s.done == s.steps:
                status = "Completed"
            elif not progress["complete"]:
                status = "Partially scheduled" if progress["finish"] else "Unscheduled"
            elif progress["missed"]:
                status = str(progress["gap"])
            elif s.late:
                status = "Step late"
            else:
                status = "On track"
        return {
            "status": status,
            "attention": status not in {"", "On track", "Completed", "No steps"},
            "series": s.series,
            "steps": s.steps,
            "done": s.done,
            "next": s.next,
            "waiting_for": s.waiting_for,
            "repeat": repeats_at(s.series, times[s.series.pk]),
            "details": " ".join(details(s)) or overlaps.get(s.series.pk, ""),
        }

    times: defaultdict[int, list[EventTime]] = defaultdict(list)
    for given in snapshot.event_times:
        times[given.series_id].append(given)
    stand = standings(snapshot, result, now)
    shown = [s for s in stand if not s.over]
    projects, events, google = [], [], []
    for standing in shown:
        if standing.series.imported:
            google.append(row(standing))
        elif standing.series.kind == Series.Kind.CHAIN:
            projects.append(row(standing))
        else:
            events.append(row(standing))
    return render(
        request,
        "planner/series_list.html",
        {
            "overview": projects + events,
            "projects": projects,
            "events": events,
            "google": google,  # folded away: many, and they change there
            "past": len(stand) - len(shown),
        },
    )


def _is_unscheduled(placement: Placement) -> bool:
    """Some of its work has no time."""
    return placement.unplaceable or any(part.no_room for part in placement.parts)


def _shown_monday(query: QueryDict, now: datetime) -> date:
    """The week the week page shows: the one of `start`, else the current one."""
    try:
        return monday_of(date.fromisoformat(query.get("start", "")))
    except ValueError:
        return monday_of(timezone.localdate(now))


def week(request: HttpRequest) -> HttpResponse:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    movable = scheduler.movable_part_pks(snapshot)
    grid = build_week(
        result.occurrences,
        _shown_monday(request.GET, now),
        now,
        timezone.get_current_timezone(),
        movable,
        result.limits,
        result.label_hours,
    )
    work_label = snapshot.work.hours if snapshot.work is not None else None
    today = next((day for day in grid.days if day.today), None)
    return render(
        request,
        "planner/week.html",
        {
            "week": grid,
            "look": config.look(),
            "today": today,
            "projects": sorted(
                ([series.pk, series.title] for series in snapshot.series if series.kind == Series.Kind.CHAIN),
                key=lambda project: str(project[1]).casefold(),
            ),
            "add_date": today.date if today is not None else grid.monday,
            "agenda": agenda(today, now) if today is not None else [],
            "today_first": "start" not in request.GET,  # a phone opens on Today, unless a week was asked for
            "this_week": monday_of(timezone.localdate(now)),
            "dialogs": week_dialogs(grid, Panels(snapshot, result, now), work_label),
            "rest_per_hour": result.limits.rest_per_hour,
            "max_rest": in_minutes(result.limits.max_rest),
            "warning": result.warning,
            "work_days": _working_intervals(snapshot, result).keys(),
        },
    )


def week_clouds(request: HttpRequest, year: int, week: int, size: int, depth: int) -> HttpResponse:
    """The noise map of an ISO week (`services/clouds.py`)."""
    if not (1 <= week <= 53 and 1 <= size <= SIZES and 1 <= depth <= len(DEPTHS)):
        raise Http404
    return HttpResponse(
        clouds(year, week, size, depth),
        content_type="image/webp",
        headers={"Cache-Control": "private, max-age=2592000"},
    )


def _shown_month(query: QueryDict, this_month: date) -> date:
    """The month the year page starts at: the one of `month` (YYYY-MM), else the current one."""
    try:
        shown = date.fromisoformat(f"{query.get('month', '')}-01")
    except ValueError:
        shown = None
    if shown is None or not 1900 <= shown.year <= 2999:  # (also keeps the window's months within `date`)
        return this_month
    return shown


def year(request: HttpRequest) -> HttpResponse:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    open_chains = {step.series_id for step in snapshot.steps if step.done_at is None}
    finished = {s.pk for s in snapshot.series if s.kind == Series.Kind.CHAIN and s.pk not in open_chains}
    this_month = month_of(monday_of(timezone.localdate(now)))  # the one this week is shown in
    grid = build_year(
        result.occurrences, _shown_month(request.GET, this_month), now, timezone.get_current_timezone(), finished
    )
    return render(request, "planner/year.html", {"year": grid, "this_month": this_month})


def series_detail(request: HttpRequest, pk: int) -> HttpResponse:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    by_pk = {s.pk: s for s in snapshot.series}
    if pk not in by_pk:
        raise Http404("No such series")
    series = by_pk[pk]
    context = {
        "series": series,
        "now": now,
        "step_form": StepForm(),
        "sizes": _block_sizes(result.limits),
        "draining_hint": Series._meta.get_field("draining").help_text,
        "waiting_for": [by_pk[need] for need in result.waiting_for.get(pk, [])],
    }
    if series.kind == Series.Kind.CHAIN:
        context |= _chain_context(series, snapshot, result, now)
    else:
        context |= _event_context(series, snapshot, result, now)
    return render(request, "planner/series_detail.html", context)


def _chain_context(
    series: Series, snapshot: scheduler.Snapshot, result: scheduler.Plan, now: datetime
) -> dict[str, object]:
    """The steps of a chain: a line each (`rows`), and what each shows once it is opened (`panels`, as data)."""
    panels = Panels(snapshot, result, now)
    ordered = panels.steps[series.pk]
    # steps before this index have work done: they keep their place and nothing goes in front of them
    floor = movable_from(ordered, {step.pk for step in ordered if panels.worked_on(step)})
    # only the latest finished work can be taken back: a whole step, or a part of the one under way
    latest = next((s for s in reversed(ordered) if s.done_at is not None or panels.worked_on(s)), None)
    placements = [result.placements[step.pk] for step in ordered]
    rows = []
    for i, step in enumerate(ordered):
        placement, due = result.placements[step.pk], panels.deadline(step)
        upcoming = next((part for part in placement.parts if not (part.done or part.no_room)), None)
        missed = due is not None and misses(placement, due.moment)
        rows.append(
            {
                "step": step,
                "placement": placement,
                "left": scheduler.hm(timedelta(minutes=panels.minutes_left(step))),
                "started": panels.worked_on(step),
                "next": day_said(timezone.localdate(upcoming.start)) if upcoming is not None else "",
                "no_room": any(part.no_room for part in placement.parts),
                # its own deadline, or the one it misses; `due_for` says whose, if another's
                "due": day_said(shown) if (shown := last_day(due.moment if due and missed else step.deadline)) else "",
                "due_for": due.whose if due is not None and missed else "",
                "missed": missed,
                "movable": i >= floor,
            }
        )
    return {
        "rows": rows,
        "unfinished": [row for row, step in zip(rows, ordered, strict=True) if step.done_at is None],
        "finished": [row for row, step in zip(rows, ordered, strict=True) if step.done_at is not None],
        "panels": {
            step.pk: panels.about(step)
            | {
                "estimate": scheduler.hm(step.length),
                "edit_url": reverse("planner:step_edit", args=(step.pk,)),
                "upcoming": panels.upcoming(step) if step.done_at is None else [],
                "finish": panels.finish(step),
                "completed": panels.completed(step, reopens=step == latest),
                "reopen": reverse("planner:step_done", args=(step.pk,))
                if step == latest and step.done_at is not None and not panels.parts[step.pk]
                else None,
            }
            for step in ordered
        },
        "progress": _progress(series, ordered, result),
        "no_time": NO_TIME_MATCHES if any(p.reason == NO_TIME_MATCHES for p in placements) else "",
        "starts": start_said(series.not_before) if series.not_before is not None else "",
        "this_year": str(timezone.localdate().year),
    }


def _gap(deadline: datetime, finish: datetime, complete: bool) -> str:
    """How far the projected finish is from the deadline, in whole days as the page shows both ("2 days late"); on the day
    of the deadline itself, and within 24 hours of a deadline with a time of its own, hours. Time to spare only when the
    finish covers all of the work (`complete`)."""
    due, end = last_day(deadline), last_day(finish)
    assert due is not None and end is not None
    days = (end - due).days
    count = f"{abs(days)} day{'' if abs(days) == 1 else 's'}"
    apart = abs(finish - deadline)
    hours = not days or (timed(deadline) and apart < timedelta(days=1))
    if finish > deadline:
        return f"{scheduler.hm(apart) if hours else count} late"
    if not complete:
        return ""
    if not hours:
        return f"{count} early"
    return f"{scheduler.hm(apart)} early" if timed(deadline) and apart else "on time"


def _event_context(
    series: Series, snapshot: scheduler.Snapshot, result: scheduler.Plan, now: datetime
) -> dict[str, object]:
    """The times of an event, its next occurrences, and how you changed them."""
    further = {given.pk: given for given in snapshot.event_times if given.series_id == series.pk}
    today = timezone.localdate(now)
    retimes: list[tuple[SeriesRetime | EventTimeRetime, str, bool, str]] = [
        (retime, said, current, url("retime_remove", retime.pk))
        for retime, said, current in retime_rows(
            (r for r in snapshot.retimes if r.series_id == series.pk), series.until, today
        )
    ]
    for given in further.values():
        mine = [r for r in snapshot.event_retimes if r.time_id == given.pk]
        retimes += [
            (retime, said, current, url("event_time_retime_remove", retime.pk))
            for retime, said, current in retime_rows(mine, given.until, today)
        ]
    skips: list[tuple[Skip | EventTimeSkip, str]] = [
        (skip, url("occurrence_restore", skip.pk)) for skip in snapshot.skips if skip.series_id == series.pk
    ]
    skips += [(skip, url("event_time_restore", skip.pk)) for skip in snapshot.event_skips if skip.time_id in further]
    upcoming = [o for o in result.occurrences if o.series.pk == series.pk and o.end >= now]
    return {
        "occurrences": [
            (
                o,
                hours_said(o.start, o.end),
                on_day(o.moved_from) if o.moved_from not in (None, o.start) else "",
                dict(zip(("kind", "id"), owner(o), strict=True)) | {"skip": skip_url(o), "restore": restore_url(o)},
            )
            for o in upcoming[:UPCOMING_OCCURRENCES]
        ],
        "repeat": repeats(series),
        "times": _times(series, further.values()),
        "skips": sorted(
            (row for row in skips if row[0].moved_to is None and row[0].original_start >= now),
            key=lambda row: row[0].original_start,
        ),
        "retimes": sorted(retimes, key=lambda row: row[0].effective_from),
    }


def _times(series: Series, further: Iterable[EventTime]) -> list[tuple[str, str, str]]:
    """The times of a repeating event of yours in words, with where each is edited and deleted."""
    if series.kind != Series.Kind.RECURRING or series.imported:
        return []
    first = (event_time_said(series), url("series_edit", series.pk), url("first_time_delete", series.pk))
    return [first] + [
        (event_time_said(given), url("event_time_edit", given.pk), url("event_time_delete", given.pk))
        for given in further
    ]


def _progress(series: Series, ordered: list[Step], result: scheduler.Plan) -> dict[str, object]:
    """The work left of a chain, and where the plan says it finishes against its deadline."""
    left = timedelta()
    ends: list[datetime] = []
    for step in ordered:
        placement = result.placements[step.pk]
        ends.extend(p.end for p in placement.parts if not p.done and not p.no_room)
        if step.done_at is None:
            done = sum((p.end - p.start for p in placement.parts if p.done), timedelta())
            left += step.length - done
    finish = max(ends) if ends and any(step.done_at is None for step in ordered) else None
    # work without a place isn't in the finish: there may be less time to spare than it seems
    complete = not any(_is_unscheduled(result.placements[step.pk]) for step in ordered)
    return {
        "left": scheduler.hm(left) if left else "",
        "finish": finish,
        "end": last_day(finish),
        "due": last_day(series.deadline),
        "missed": finish is not None and series.deadline is not None and finish > series.deadline,
        "timed": series.deadline is not None and timed(series.deadline),
        "complete": complete,
        "gap": _gap(series.deadline, finish, complete) if series.deadline and finish else "",
    }


# --- series


@action("added a project or event", form=True)
def series_new(request: HttpRequest) -> HttpResponse:
    kind = Series.Kind.CHAIN if request.GET.get("kind") == "chain" else Series.Kind.SINGLE
    form = SeriesForm(request.POST or None, initial={"kind": kind} | _asked_for(request.GET))
    form.fields["priority"].disabled = True
    if request.method == "POST" and form.is_valid():
        return HttpResponseRedirect(detail_url(editing.save_series(form).pk))
    context = {"form": form, "series": None, "home": reverse("planner:series_list"), "map": _schedule_map(form)}
    return TemplateResponse(request, "planner/series_form.html", context)


def _asked_for(query: QueryDict) -> dict[str, object]:
    """What the week's short form already held, when "more options" leads to the full one."""
    found: dict[str, object] = {}
    title, minutes = str(query.get("title", "")), str(query.get("minutes", ""))
    if title:
        found["title"] = title
    if minutes.isdecimal():
        found["duration_minutes"] = int(minutes)
    try:
        start = datetime.fromisoformat(str(query.get("start", "")))
    except ValueError:
        return found
    return found | {"start": start if timezone.is_aware(start) else timezone.make_aware(start)}


# --- added from the week


def _not_saved(form: SeriesForm | StepForm) -> HttpResponse:
    """What is wrong with a short form, shown in its dialog, which keeps what was typed."""
    return HttpResponse(format_html_join("", "<p>{}</p>", ((said,) for said in _wrong(form))), status=422)


def _wrong(form: SeriesForm | StepForm) -> list[str]:
    """What is wrong with a form, each in a sentence that stands without its field."""
    wrong = []
    for name, errors in form.errors.as_data().items():
        label = form.fields[name].label or name.replace("_", " ").capitalize() if name in form.fields else ""
        for error in errors:
            said = " ".join(map(str, error.messages))
            ours = not label or error.code not in {"invalid", "min_value", "max_value", "max_length"}
            wrong.append(said if ours else f"{label}: {said}")
    return wrong


def _added(request: HttpRequest, series: Series, what: str) -> None:
    messages.success(request, format_html('Added <a href="{}">{}</a>.', detail_url(series.pk), what))


@action("added a project or event")
def quick_series(request: HttpRequest) -> HttpResponse:
    """A one-off event, or a project with the usual settings, from the week."""
    title = request.POST.get("title", "")
    if request.POST.get("what") == "event":
        values = {"title": title, "kind": Series.Kind.SINGLE, "duration_minutes": request.POST.get("minutes", "")}
        start_fields = {"start_0": request.POST.get("date", ""), "start_1": request.POST.get("time", "")}
        form = with_defaults(SeriesForm, values, posted=start_fields)
    else:
        form = with_defaults(SeriesForm, {"title": title, "kind": Series.Kind.CHAIN})
    if not form.is_valid():
        return _not_saved(form)
    if form.cleaned_data["kind"] == Series.Kind.CHAIN:
        series = editing.save_series(form)
        _added(request, series, series.title)
        return back(request)
    start: datetime | None = form.cleaned_data["start"]
    minutes: int | None = form.cleaned_data["duration_minutes"]
    assert start is not None and minutes is not None  # a single event is not valid without them
    series, overlaps = editing.add_event(form)
    _added(request, series, series.title)
    warn_overlaps(request, overlaps)
    return _follow(request, detail_url(series.pk), start, minutes)


@action("added a step")
def quick_step(request: HttpRequest) -> HttpResponse:
    """A step at the end of a project picked in the week."""
    series = posted_object(request, Series.objects.filter(kind=Series.Kind.CHAIN), "series")
    values = {"title": request.POST.get("title", ""), "duration_minutes": request.POST.get("minutes", "")}
    form = with_defaults(StepForm, values)
    if not form.is_valid():
        return _not_saved(form)
    step = editing.add_step(series, form)
    _added(request, series, f"{step.title} to {series.title}")
    return back(request)


@action("edited a project or event", form=True)
def series_edit(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    name = series.title  # (the form changes the series, also when it isn't valid)
    form = (ImportedSeriesForm if series.imported else SeriesForm)(request.POST or None, instance=series)
    form.fields["priority"].disabled = True
    if request.method == "POST" and form.is_valid():
        try:
            return HttpResponseRedirect(detail_url(editing.save_series(form).pk))
        except PlannerError as error:  # its time runs into another of its times
            form.add_error(None, str(error))
    context = {
        "form": form,
        "series": series,
        "name": name,
        "home": detail_url(pk),
        "map": _schedule_map(form),
        "other_times": [(given, event_time_said(given)) for given in series.times.all()]
        if series.kind == Series.Kind.RECURRING
        else [],
        "deleting": deleting_series(series, name),
    }
    return TemplateResponse(request, "planner/series_form.html", context)


@action("deleted a project or event")
def series_delete(request: HttpRequest, pk: int) -> HttpResponse:
    where = detail_url(pk)
    with refusals(request):
        series = get_object_or_404(Series, pk=pk)
        title = series.title
        editing.delete_series(series)
        changing(request, f"Deleted “{title}”.")
        where = reverse("planner:series_list")
    return HttpResponseClientRedirect(where)


# --- the further times of an event


def _event_time_form(request: HttpRequest, given: EventTime) -> HttpResponse:
    form = EventTimeForm(request.POST or None, instance=given)
    pk, series = given.pk, given.series
    if request.method == "POST" and form.is_valid():
        try:
            editing.save_event_time(form)
            return HttpResponseRedirect(detail_url(series.pk))
        except PlannerError as error:
            given.pk = pk  # (a new one wasn't saved after all)
            form.add_error(None, str(error))
    replaces = pk is not None and given.retimes.exists()
    context = {"form": form, "series": series, "given": given, "replaces": replaces}
    return TemplateResponse(request, "planner/event_time_form.html", context)


@action("added a time to an event", form=True)
def event_time_new(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series.objects.exclude(IMPORTED), pk=pk, kind=Series.Kind.RECURRING)
    return _event_time_form(
        request, EventTime(series=series, duration_minutes=series.duration_minutes or 0, rrule="FREQ=WEEKLY")
    )


@action("changed a time of an event", form=True)
def event_time_edit(request: HttpRequest, pk: int) -> HttpResponse:
    return _event_time_form(request, get_object_or_404(EVENT_TIMES, pk=pk))


@action("deleted a time of an event")
def event_time_delete(request: HttpRequest, pk: int) -> HttpResponse:
    given = get_object_or_404(EVENT_TIMES, pk=pk)
    editing.delete_event_time(given)
    changing(request, f"Deleted a time of “{given.series.title}”.")
    return HttpResponseClientRedirect(detail_url(given.series_id))


@action("deleted a time of an event")
def first_time_delete(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    with refusals(request):
        editing.delete_first_time(series)
        changing(request, f"Deleted a time of “{series.title}”.")
    return HttpResponseClientRedirect(detail_url(pk))


# --- labels


def _labels_url() -> str:
    return reverse("planner:series_list") + "?view=availability"


@action("added a schedule", form=True)
def label_new(request: HttpRequest) -> HttpResponse:
    form = LabelForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        editing.save_label(form)
        return HttpResponseRedirect(_labels_url())
    return TemplateResponse(request, "planner/label_form.html", {"form": form, "label": None, "map": _label_map()})


@action("edited a schedule", form=True)
def label_edit(request: HttpRequest, pk: int) -> HttpResponse:
    label = get_object_or_404(Label, pk=pk)
    name = label.name  # (the form changes the label, also when it isn't valid)
    form = LabelForm(request.POST or None, instance=label)
    if request.method == "POST" and form.is_valid():
        editing.save_label(form)
        return HttpResponseRedirect(_labels_url())
    times = [(given, times_of(given, timezone.now())) for given in label.times.prefetch_related("retimes")]
    context = {"form": form, "label": label, "name": name, "deleting": deleting(label), "times": times}
    context["map"] = _label_map(pk)
    return TemplateResponse(request, "planner/label_form.html", context)


def _label_map(pk: int | None = None) -> dict[str, object]:
    """Two weeks beside a schedule's form: its own hours, and those it could exclude."""
    now = timezone.now()
    times, weeks = scheduler.current(now)[1].label_hours, []
    for later in (0, 1):
        week = label_week(times, now, pk, later)
        own = week.hours.pop(pk, []) if pk is not None else None  # (None: a new one has the days and times you type)
        weeks.append({"title": week.title, "own": own, "others": week.hours})
    return {"weeks": weeks}


def _schedule_map(form: SeriesForm | ImportedSeriesForm) -> dict[str, object] | None:
    """Two weeks beside a project's form: the hours of each schedule it can choose ("": none)."""
    if "kind" not in form.fields or form["kind"].value() != Series.Kind.CHAIN:
        return None
    now = timezone.now()
    times = scheduler.current(now)[1].label_hours
    labels = {label.pk: label for label in Label.objects.prefetch_related("outside")}
    weeks = [
        {
            "schedules": {
                "" if pk is None else str(pk): {
                    "title": week.title,
                    "all": week.all_time,
                    "stretches": week.stretches,
                    "style": "--series: var(--faint)" if pk is None else series_style(labels[pk].color),
                }
                for pk, week in covered(labels.values(), times, now, later).items()
            }
        }
        for later in (0, 1)
    ]
    return {"weeks": weeks}


@action("deleted a schedule")
def label_delete(request: HttpRequest, pk: int) -> HttpResponse:
    editing.delete_label(get_object_or_404(Label, pk=pk))
    return HttpResponseClientRedirect(_labels_url())


def _label_url(label_id: int) -> str:
    return reverse("planner:label_edit", args=(label_id,))


def _time_form(request: HttpRequest, given: LabelTime) -> HttpResponse:
    form = LabelTimeForm(request.POST or None, instance=given)
    if request.method == "POST" and form.is_valid():
        editing.save_label_time(form)
        return HttpResponseRedirect(_label_url(given.label_id))
    context: dict[str, object] = {"form": form, "label": given.label, "given": given}
    if given.pk is not None:  # (a new time can't be asked for its changes)
        ahead = given.skips.filter(moved_to=None, original_start__gte=timezone.now())
        context |= {
            "skips": ahead.order_by("original_start"),
            "retimes": retime_rows(given.retimes.all(), given.until, timezone.localdate()),
        }
    return TemplateResponse(request, "planner/label_time_form.html", context)


@action("added schedule hours", form=True)
def label_time_new(request: HttpRequest, pk: int) -> HttpResponse:
    return _time_form(request, LabelTime(label=get_object_or_404(Label, pk=pk, all_time=False)))


@action("changed schedule hours", form=True)
def label_time_edit(request: HttpRequest, pk: int) -> HttpResponse:
    return _time_form(request, get_object_or_404(LabelTime.objects.select_related("label"), pk=pk))


@action("deleted schedule hours")
def label_time_delete(request: HttpRequest, pk: int) -> HttpResponse:
    given = get_object_or_404(LabelTime, pk=pk)
    editing.delete_label_time(given)
    return HttpResponseClientRedirect(_label_url(given.label_id))


@action("skipped schedule hours")
def label_time_skip(request: HttpRequest, pk: int) -> HttpResponse:
    given = get_object_or_404(LabelTime, pk=pk)
    with refusals(request):
        editing.skip_occurrence(given, posted_occurrence(request))
    return HttpResponseRedirect(next_url(request) or _label_url(given.label_id))


@action("put schedule hours back")
def label_skip_restore(request: HttpRequest, pk: int) -> HttpResponse:
    skip = get_object_or_404(LabelTimeSkip.objects.select_related("time"), pk=pk)
    editing.restore_occurrence(skip)
    return HttpResponseRedirect(next_url(request) or _label_url(skip.time.label_id))


@action("put the repeating hours back")
def label_retime_remove(request: HttpRequest, pk: int) -> HttpResponse:
    retime = get_object_or_404(LabelTimeRetime.objects.select_related("time"), pk=pk)
    editing.remove_retime(retime)
    return HttpResponseRedirect(next_url(request) or _label_url(retime.time.label_id))


# --- priorities


@action("changed the priorities", form=True)
def priorities_page(request: HttpRequest) -> HttpResponse:
    """Where the priority rows are posted. They live on the plan page, so a GET goes there."""
    if request.method == "POST":
        series = posted_object(request, Series, "series")
        kind = "join" if request.POST.get("join") else "gap"
        try:
            priorities.place(series, **{kind: int(request.POST.get(kind, ""))})
        except ValueError:
            messages.warning(request, "Choose a row in the list.")
    return HttpResponseRedirect(reverse("planner:series_list") + "?view=priorities")


# --- steps and parts


@action("added a step")
def step_add(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = StepForm(request.POST)
    with refusals(request):
        if not form.is_valid():
            if any(form.has_error(name, "required") for name in ("title", "duration_minutes")):
                raise PlannerError("Enter a title and duration for this step.")
            raise PlannerError(" ".join(_wrong(form)))
        after = request.POST.get("after", "")
        editing.add_step(series, form, after=int(after) if after.isdecimal() else None)
    return back(request, pk)


def _block_sizes(limits: Limits, step: Step | None = None) -> dict[str, object]:
    """What the blocks of a step have to keep to, for the words beside its duration: the longest one (None: any), the
    shortest when none is given, and the minutes that have a place already."""
    held = [] if step is None else [part for part in step.parts.all() if part.pinned or part.done_at is not None]
    return {
        "max": in_minutes(limits.block) if limits.block is not None else None,
        "min": DEFAULT_MIN_PART_MINUTES,
        "held": in_minutes(sum((part.end - part.start for part in held), timedelta())),
        "done": step is not None and step.done_at is not None,
    }


@action("edited a step", form=True)
def step_edit(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step.objects.select_related("series"), pk=pk)
    title = step.title  # (the form changes the step, also when it isn't valid)
    recorded_unit = step.unit if step.unit and step.parts.filter(amount__isnull=False).exists() else ""
    form = StepForm(request.POST or None, instance=step)
    if request.method == "POST" and form.is_valid():
        editing.save_step(form)
        return HttpResponseRedirect(next_url(request) or f"{detail_url(step.series_id)}#step-{step.pk}")
    context = {
        "form": form,
        "step": step,
        "title": title,
        "recorded_unit": recorded_unit,
        "sizes": _block_sizes(scheduler.usual_limits(config.values()), step),
        # "pages" -> "page counts"; a unit of another kind isn't bent into a word
        "recorded": f"{recorded_unit[:-1]} counts" if recorded_unit in COUNTED else "quantities",
        # what a later earliest start would let go of
        "fixed": [
            (local_iso(part.start), at_said(part.start))
            for part in step.parts.filter(pinned=True, done_at__isnull=True)
        ],
    }
    return TemplateResponse(request, "planner/step_form.html", context)


@action("edited a step")
def step_about(request: HttpRequest, pk: int) -> HttpResponse:
    """A step's description and both its limits, together as one change; what isn't posted stays as it is."""
    step = get_object_or_404(Step, pk=pk)
    form = StepAboutForm(request.POST)
    with refusals(request):
        if not form.is_valid():
            refuse(request, {name: " ".join(map(str, errors)) for name, errors in form.errors.items()})
            return back(request, step.series_id)
        given, saved = form.given(), []
        details: list[str] = []
        if "description" in given and editing.save_notes(step, given["description"]):
            saved.append("description")
        if "start" in given or "deadline" in given:
            start = given.get("start", own_start(step, timezone.now()))
            deadline = given.get("deadline", step.deadline)
            window = editing.set_window(step, start, deadline)
            if window.changed:
                saved.append("dates")
                details.append(f"Earliest start: {start_said(start) if start else 'none'}")
                details.append(f"Deadline: {deadline_said(deadline) if deadline else 'none'}")
            if window.released:
                details.append(f"Removed the fixed time {' and '.join(map(at_said, window.released))}")
        if saved:
            changing(request, f"{' and '.join(saved).capitalize()} saved for “{step.title}”.", *details)
    return back(request, step.series_id)


@action("deleted a step")
def step_delete(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step, pk=pk)
    editing.delete_step(step)
    changing(request, f"Deleted “{step.title}”.")
    return HttpResponseClientRedirect(detail_url(step.series_id))


@action("re-arranged the steps")
def step_reorder(request: HttpRequest, pk: int) -> HttpResponse:
    """Move a step to place `to` (1 is first), or one place `direction` up or down."""
    step = get_object_or_404(Step, pk=pk)
    with refusals(request):
        by = {"up": -1, "down": 1}.get(request.POST.get("direction", ""))
        if by is None:
            place = posted_int(request, "to", "Choose a position in the list.")
        else:
            place = Step.objects.filter(series=step.series_id, position__lte=step.position).count() + by
        editing.move_step_to(step, place)
    return back(request, step.series_id)


@action("moved a step")
def step_move(request: HttpRequest, pk: int) -> HttpResponse:
    """The rest of a step from where one of its parts was dropped in the week: that is its earliest start now."""
    step = get_object_or_404(Step, pk=pk)
    form = MoveStepForm(request.POST)
    with refusals(request):
        when: datetime | None = form.cleaned_data["when"] if form.is_valid() else None
        if when is None:
            raise PlannerError("Enter a date and a start time.")
        editing.move_step(step, when)
        changing(request, f"No remaining work on “{step.title}” will be scheduled before {times_now().start(when)}.")
        first = step.parts.filter(done_at__isnull=True).order_by("index").first()
        if first is not None:
            return _follow(request, detail_url(step.series_id), first.start, in_minutes(first.length))
    return back(request, step.series_id)


@action("completed a step")
def step_done(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step.objects.select_related("series"), pk=pk)
    with refusals(request):
        done = request.POST.get("done") == "1"
        editing.set_done(step, done=done)
        changing(request, f"{'Completed' if done else 'Reopened'} “{step.title}”.")
    return back(request, step.series_id)


def _part_said(part: StepPart) -> str:
    """A step of one part is called by its name alone."""
    parts = list(part.step.parts.order_by("index").values_list("pk", flat=True))
    return f"block {parts.index(part.pk) + 1} of “{part.step.title}”" if len(parts) > 1 else f"“{part.step.title}”"


@action("completed a block")
def part_done(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(PARTS, pk=pk)
    with refusals(request):
        done = request.POST.get("done") == "1"
        editing.set_part_done(part, done=done)
        changing(request, f"{'Completed' if done else 'Reopened'} {_part_said(part)}.")
    return back(request, part.step.series_id)


@action("saved progress")
def part_partly_done(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(PARTS, pk=pk)
    resume = request.POST.get("resume", "")
    with refusals(request):
        if "reached" in request.POST:
            reached = posted_int(request, "reached", "Enter the total as a whole number.")
            done = editing.set_part_amount_done(part, reached, resume, reached=True)
            said, start = f"{reached} of {part.step.amount} {part.step.unit} completed", done.start
            if done.finished:
                changing(request, "Progress saved.", said, "Step completed")
                return back(request, part.step.series_id)
        else:
            minutes = posted_int(request, "minutes", "Enter the number of minutes worked.")
            start = editing.set_part_partly_done(part, minutes, resume)
            said = f"{lasting(minutes)} completed"
        when = "Remaining work is unscheduled" if start is None else f"Work resumes {at_said(start)}"
        changing(request, "Progress saved.", said, when)
    return back(request, part.step.series_id)


def _placed(part: StepPart, start: datetime | None, minutes: int | None) -> str:
    """What was done to a block: completed work is corrected, other work is fixed where you put it."""
    title = f"“{part.step.title}”"
    if part.done_at is not None:
        return f"Recorded time of {title} corrected."
    return f"Fixed {title} {at_said(start)}." if start is not None else f"{title} changed to {lasting(minutes or 0)}."


@action("fixed a time")
def part_fix(request: HttpRequest, pk: int) -> HttpResponse:
    """Put one part at an exact time (`when_0`, `when_1`). It keeps its length, unless another is asked for (`minutes`)."""
    part = get_object_or_404(PARTS, pk=pk)
    step, form = part.step, MoveStepForm(request.POST)
    with refusals(request):
        start: datetime | None = form.cleaned_data["when"] if form.is_valid() else None
        if start is None or not request.POST.get("when_1"):
            raise PlannerError("Enter a date and a start time.")
        minutes = (
            posted_int(request, "minutes", "Enter the duration in whole minutes.")
            if "minutes" in request.POST
            else None
        )
        opens = own_start(step, timezone.now())
        if part.done_at is None and opens is not None and start < opens:
            raise PlannerError("This is before the earliest start. Edit the step's dates first.")
        warn_overlaps(request, editing.place_part(part, start, minutes, fix=True))
        changing(request, _placed(part, start, minutes))
        return _follow(request, detail_url(step.series_id), start, minutes or in_minutes(part.length))
    return back(request, step.series_id)


@require_GET
def part_preview(request: HttpRequest, pk: int) -> HttpResponse:
    """What fixing a part at a time (`start`, by the clock on the wall, for `minutes`) would run into. Saves nothing."""
    part = get_object_or_404(PARTS, pk=pk)
    try:
        start = datetime.fromisoformat(request.GET.get("start", ""))
        minutes = int(request.GET.get("minutes", ""))
    except ValueError:
        return JsonResponse({"warnings": []})
    if not 0 < minutes <= 24 * 60 or timezone.is_aware(start):
        return JsonResponse({"warnings": []})
    _snapshot, plan = scheduler.current_synced()
    return JsonResponse({"warnings": consequences(plan, part, timezone.make_aware(start), minutes)})


@action("released a fixed time")
def part_unpin(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(PARTS, pk=pk)
    editing.unpin_part(part)
    changing(request, f"“{part.step.title}” will be scheduled automatically.")
    return back(request, part.step.series_id)


# --- occurrences of an event


@action("skipped an event")
def occurrence_skip(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    return _skip(request, series, series)


def _skip(request: HttpRequest, timed: Series | EventTime, series: Series) -> HttpResponse:
    with refusals(request):
        original = posted_occurrence(request)
        editing.skip_occurrence(timed, original)
        changing(request, f"Skipped “{series.title}” {at_said(original)}.")
    return back(request, series.pk)


@action("skipped an event")
def event_time_skip(request: HttpRequest, pk: int) -> HttpResponse:
    given = get_object_or_404(EVENT_TIMES, pk=pk)
    return _skip(request, given, given.series)


@action("put an event back")
def occurrence_restore(request: HttpRequest, pk: int) -> HttpResponse:
    skip = get_object_or_404(Skip.objects.select_related("series"), pk=pk)
    return _restore(request, skip, skip.series)


@action("put an event back")
def event_time_restore(request: HttpRequest, pk: int) -> HttpResponse:
    skip = get_object_or_404(EventTimeSkip.objects.select_related("time__series"), pk=pk)
    return _restore(request, skip, skip.time.series)


def _restore(request: HttpRequest, skip: Skip | EventTimeSkip, series: Series) -> HttpResponse:
    with refusals(request):
        editing.restore_occurrence(skip)
        changing(request, f"Restored “{series.title}”.")
    return back(request, series.pk)


@action("put the later events back")
def retime_remove(request: HttpRequest, pk: int) -> HttpResponse:
    retime = get_object_or_404(SeriesRetime.objects.select_related("series"), pk=pk)
    with refusals(request):
        editing.remove_retime(retime)
    return back(request, retime.series_id)


@action("put the later events back")
def event_time_retime_remove(request: HttpRequest, pk: int) -> HttpResponse:
    retime = get_object_or_404(EventTimeRetime.objects.select_related("time__series"), pk=pk)
    with refusals(request):
        editing.remove_retime(retime)
    return back(request, retime.time.series_id)


# --- when and how long


@action("changed a time")
def place(request: HttpRequest) -> HttpResponse:
    """Move one block, resize it, or both: `kind` says whether `id` is a part, a time of a label, a further time of
    an event or a series (these with the `start` of an occurrence and, when it recurs, the `scope`). `when_0` is the
    date and `when_1` the start time; the length is `minutes`, or follows from the time `end` (one that is not after the start means the next day).
    What isn't posted, the start or the length, stays as it is."""
    part: StepPart | None = None
    timed: Series | EventTime | LabelTime
    match request.POST.get("kind"):
        case "part":
            part = posted_object(request, PARTS)
            timed = part.step.series
        case "label":
            timed = posted_object(request, LabelTime)
        case "time":
            timed = posted_object(request, EVENT_TIMES)
        case _:
            timed = posted_object(request, Series)
    if isinstance(timed, LabelTime):
        name, page = f"“{timed.label.name}” hours", _label_url(timed.label_id)
    else:
        event = timed.series if isinstance(timed, EventTime) else timed
        name, page = f"“{event.title}”", detail_url(event.pk)
    with refusals(request):
        start, minutes = _posted_place(request)
        if part is not None:
            overlaps = editing.place_part(part, start, minutes)
        else:
            original, scope = posted_occurrence(request), request.POST.get("scope", "one")
            overlaps = editing.place_occurrence(timed, original, start, minutes, scope)
        warn_overlaps(request, overlaps)
        if part is not None:
            changing(request, _placed(part, start, minutes))
        elif start is not None and "minutes" in request.POST:  # stretched at its top
            changing(request, f"Changed {name} to {hours_said(start, start + timedelta(minutes=minutes or 0))}.")
        elif start is not None:
            changing(request, f"Moved {name} to {times_now().start(start)}.")
        else:
            changing(request, f"Changed {name} to {lasting(minutes or 0)}.")
        if start is not None:
            return _follow(request, page, start, minutes or 0)
    return HttpResponseRedirect(next_url(request) or page)


def _follow(request: HttpRequest, home: str, start: datetime, minutes: int) -> HttpResponse:
    """Back to the page (`home` if it isn't said), but from a week that no longer shows what was moved to the week where it is now."""
    page, week_page = urlsplit(next_url(request) or ""), reverse("planner:week")
    if page.path == week_page:
        shown = _shown_monday(QueryDict(page.query), timezone.now())
        first, last = (timezone.localdate(moment) for moment in (start, start + timedelta(minutes=minutes)))
        if first >= shown + timedelta(days=7) or last < shown:
            return HttpResponseRedirect(f"{week_page}?start={monday_of(first).isoformat()}")
    return HttpResponseRedirect(next_url(request) or home)


def _posted_place(request: HttpRequest) -> tuple[datetime | None, int | None]:
    """The new start and length in minutes; None is what stays as it is."""
    form = MoveStepForm(request.POST)
    start: datetime | None = form.cleaned_data["when"] if form.is_valid() else None
    if "minutes" in request.POST:
        if start is None and "when_0" in request.POST:
            raise PlannerError("Enter a date and a start time.")
        return start, posted_int(request, "minutes", "Enter the duration in minutes.")
    if "end" not in request.POST:
        if start is None:
            raise PlannerError("Enter a date and a start time.")
        return start, None
    try:
        end_time = time.fromisoformat(request.POST["end"])
    except ValueError:
        end_time = None
    if start is None or end_time is None:
        raise PlannerError("Enter a date, a start time and an end time.")
    end = datetime.combine(timezone.localtime(start).date(), end_time, tzinfo=timezone.get_current_timezone())
    return start, in_minutes((end if end > start else end + timedelta(days=1)) - start)


@action("changed a day's budget")
def day_budget(request: HttpRequest) -> HttpResponse:
    """Give one day (`date`) a daily budget of its own (`minutes`), or the usual one back (`usual`)."""
    with refusals(request):
        try:
            day = date.fromisoformat(request.POST.get("date", ""))
        except ValueError:
            raise PlannerError("Enter a valid date.") from None
        whose = f"{day_name(day, timezone.localdate())}'s"
        if "usual" in request.POST:
            editing.set_day_budget(day, None)
            changing(request, f"{whose} energy budget restored to the default.")
        elif "unlimited" in request.POST:
            editing.set_day_budget(day, None, unlimited=True)
            changing(request, f"{whose} energy budget changed to Unlimited.")
        else:
            minutes = posted_int(request, "minutes", "Enter a budget in minutes.")
            editing.set_day_budget(day, minutes)
            changing(request, f"{whose} energy budget changed to {lasting(minutes)}.")
    return back(request)


def _working_intervals(
    snapshot: scheduler.Snapshot, result: scheduler.Plan
) -> dict[date, list[scheduler.LabelOccurrence]]:
    days: dict[date, list[scheduler.LabelOccurrence]] = {}
    if snapshot.work and snapshot.work.hours:
        for item in result.label_times:
            if item.time.label_id == snapshot.work.hours:
                days.setdefault(timezone.localdate(item.start), []).append(item)
    return days


@action("took a day off")
def day_off(request: HttpRequest) -> HttpResponse:
    """Skip every working interval together, including split shifts, in one undoable change."""
    try:
        day = date.fromisoformat(request.POST.get("date", ""))
    except ValueError:
        raise Http404 from None
    with transaction.atomic():
        hours = _working_intervals(*scheduler.current()).get(day, [])
        if not hours or any(timezone.localdate(item.moved_from or item.start) != day for item in hours):
            messages.warning(
                request, "This day can't be taken off because its working hours were moved or already skipped."
            )
        else:
            for item in hours:
                LabelTimeSkip.objects.update_or_create(
                    time=item.time, original_start=item.key, defaults={"moved_to": None}
                )
            scheduler.replan()
            changing(request, f"{day_name(day, timezone.localdate())} taken off.")
    return back(request)


# --- the planner as a whole


@action("changed the settings", form=True)
def settings_page(request: HttpRequest) -> HttpResponse:
    stored = config.values()
    form = SettingsForm(request.POST or None, initial=stored)
    if request.method == "POST" and ("reset" in request.POST or form.is_valid()):
        if "reset" in request.POST:
            config.save({d.key: None for d in config.definitions()})
        else:
            config.save({key: form.cleaned_data[key] for key in stored})
        scheduler.replan()
        now = config.values()
        altered = [
            f"{d.label} changed from {d.shown(stored[d.key])} to {d.shown(now[d.key])}"
            for d in config.definitions()
            if now[d.key] != stored[d.key]
        ]
        if altered:
            changing(request, ". ".join(altered))
        messages.success(request, "Settings saved and the plan updated.")
        return HttpResponseRedirect(reverse("planner:settings"))
    rows = [
        {
            "definition": d,
            "field": form[d.key],
            "default": d.shown(d.default),
            "hint": d.hint(stored[d.key]),
            "switch": form[f"{d.key}_unbounded"] if d.unbounded is not None else None,
            "value": stored[d.key],
            "changed": stored[d.key] != d.default,
        }
        for d in config.definitions()
        if d not in config.LOOKS
    ]
    labels = label_rows(timezone.now())
    google = {
        "configured": google_sync.configured(),
        "calendar": django_settings.GOOGLE_CALENDAR_ID,
        "service_account": google_sync.service_account_email(),
        "state": google_sync.state(),
        "imported": Series.objects.filter(google_event_id__isnull=False).count(),
    }
    return TemplateResponse(
        request,
        "planner/settings.html",
        {
            "rows": rows,
            "examples": _rest_examples(stored),
            "looks": [
                {"name": d.key.removeprefix(config.LOOK), "field": form[d.key], "definition": d} for d in config.LOOKS
            ],
            "look": config.look(stored),
            "presets": config.PRESETS,
            "samples": _samples(),
            "clouds_week": _clouds_week(timezone.localdate()),
            "form": form,
            "google": google,
            "work": _work_context(labels),
        },
    )


def _rest_examples(stored: dict[str, int]) -> list[dict[str, object]]:
    """What draining activities of a few lengths cost with the stored settings (`settings.js` follows what you type)."""
    limits = scheduler.usual_limits(stored)
    lengths = [timedelta(minutes=minutes) for minutes in (30, 60, 90, 120, 180)]
    budget = stored["max_daily_minutes"]
    return [
        {
            "minutes": in_minutes(length),
            "duration": scheduler.hm(length),
            # a day with nothing else in it, said as the week says it
            "day": Day(
                timezone.localdate(),
                budget=None if budget == config.UNLIMITED else budget,
                drained=in_minutes(length),
            ),
            "rest": scheduler.hm(limits.rest_for(length)),
        }
        for length in lengths
    ]


def _clouds_week(day: date) -> str:
    """The address of the clouds of the week of a day, up to their size and depth: the page adds what you pick."""
    year, week, _weekday = day.isocalendar()
    return reverse("planner:clouds", args=[year, week, 1, 1]).removesuffix("/1/1.webp")


def _samples() -> list[list[dict[str, object]]]:
    """Events to try the look on, a list for each of the days shown; in percent of the height of the preview."""
    days = [
        [("Deep work", "Klein", 0, 62), ("Gym", "Vermilion", 62, 38)],
        [("Choir", "Violet", 8, 40), ("Notes", "Graphite", 48, 52)],
        [("Lunch", "Acid", 0, 27), ("Reading", "Jade", 27, 73)],
        [("Travel", "Putty", 0, 48), ("Call", "Lemon", 54, 27)],
    ]
    return [
        [
            {"name": name, "color": palette.PRESS[color].color, "top": top, "height": height}
            for name, color, top, height in day
        ]
        for day in days
    ]


def _work_context(labels: list[LabelRow]) -> dict[str, object]:
    """The work calendar's part of the Google block."""
    if not work_calendar.configured():
        return {"configured": False}
    now, series = timezone.now(), work_calendar.series()
    work = work_calendar.load(series, {row.label.pk for row in labels if row.times})
    return {
        "configured": True,
        "calendar": django_settings.GOOGLE_WORK_CALENDAR_ID,
        "series": series,
        "read_at": work.read_at,
        "ahead": sum(end > now for _, end in work.busy),
        "warning": work.warning(now),
        "state": work_calendar.state(),
        "hours": WorkHoursForm(initial={"label": work.hours}),
    }


@action("picked your working hours")
def work_hours(request: HttpRequest) -> HttpResponse:
    """Which label's time is taken when the work calendar can't be read."""
    form = WorkHoursForm(request.POST)
    if form.is_valid():
        config.set_work_hours(form.cleaned_data["label"])
        scheduler.replan()
    else:
        messages.warning(request, "Select a schedule with working hours.")
    return HttpResponseRedirect(reverse("planner:settings") + "#google")


@require_POST
@reports_changes
def google_sync_now(request: HttpRequest) -> HttpResponse:
    """Read Google Calendar now instead of at the next background sync (not undoable: Google owns it)."""
    results = google_sync.sync_all()
    if not results:
        messages.warning(request, "Google Calendar is not configured.")
    elif all(not result.error for result in results):
        messages.success(request, f"Calendars synced at {timezone.localtime():%H:%M}.")
    else:
        for result in results:
            (messages.warning if result.error else messages.success)(request, str(result))
    return HttpResponseRedirect(reverse("planner:settings") + "#google")


@require_POST
@reports_changes
def undo(request: HttpRequest) -> HttpResponse:
    """Undo the latest change (`revision`, when it comes from a button, must still be the latest)."""
    with refusals(request):
        revision = (
            posted_int(request, "revision", "This change can no longer be undone.")
            if request.POST.get("revision")
            else None
        )
        changing(request, f"Undid: {history.undo(revision)}")
    return back(request)
