from collections import defaultdict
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
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from django_htmx.http import HttpResponseClientRedirect
from pydantic import ValidationError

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
    reports_changes,
    warn_overlaps,
)
from .dialogs import week_dialogs
from .forms import (
    STEP_TITLE_LENGTH,
    ImportedSeriesForm,
    LabelForm,
    LabelTimeForm,
    MoveStepForm,
    SeriesForm,
    SettingsForm,
    StepDeadlineForm,
    StepForm,
    WorkHoursForm,
    with_defaults,
)
from .models import (
    DayBudget,
    KeptFree,
    Label,
    LabelTime,
    LabelTimeRetime,
    LabelTimeSkip,
    Series,
    SeriesRetime,
    Skip,
    Step,
    StepPart,
    WorkBlock,
)
from .services import (
    config,
    editing,
    google_sync,
    history,
    laptop,
    meetings,
    priorities,
    scheduler,
    work_calendar,
    work_projects,
)
from .services.amounts import Left, work_left
from .services.clouds import DEPTHS, SIZES, clouds
from .services.editing import PlannerError
from .services.local_time import local_clock
from .services.overview import LabelRow, Standing, deleting, label_rows, movable_from, standings, times_of
from .services.weekview import agenda, build_week, monday_of
from .services.yearview import build_year, month_of
from .solver import Placement, in_minutes

UPCOMING_OCCURRENCES = 10
PARTS = StepPart.objects.select_related("step__series")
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

    def reason(step: Step) -> str:
        return result.placements[step.pk].reason

    steps: defaultdict[int, list[Step]] = defaultdict(list)
    for step in snapshot.steps:
        steps[step.series_id].append(step)

    def gap(series: Series) -> str:
        """How late the project as a whole is planned to finish, or ""."""
        if series.kind != Series.Kind.CHAIN:
            return ""
        progress = _progress(series, steps[series.pk], result)
        return str(progress["gap"]) if progress["missed"] else ""

    def row(s: Standing) -> dict[str, object]:
        return {
            "series": s.series,
            "steps": s.steps,
            "done": s.done,
            "next": s.next,
            "waiting_for": s.waiting_for,
            "late": bool(s.late),
            "gap": gap(s.series),
            "late_notes": " ".join(
                [*(f"{step.title}: {reason(step)}." for step in s.late if reason(step))]
                + result.notes.get(s.series.pk, [])
            ),
            "cannot": "; ".join(
                f"{step.title}: {reason(step)}" if reason(step) else step.title for step in s.unplaceable
            )
            or None,
        }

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
    actionable = set(scheduler.next_part_pks(snapshot).values())
    grid = build_week(
        meetings.shown(result.occurrences, snapshot.work),
        _shown_monday(request.GET, now),
        now,
        timezone.get_current_timezone(),
        movable,
        result.limits,
        result.label_times,
        _amounts_left(snapshot, actionable),
    )
    tomorrow = timezone.localdate(now) + timedelta(days=1)
    work_label = snapshot.work.hours if snapshot.work is not None else None
    today = next((day for day in grid.days if day.today), None)
    synced = work_projects.status(snapshot, now)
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
            "dialogs": week_dialogs(grid, actionable, tomorrow, work_label, synced.parts),
            "synced": synced,
            "laptop": laptop.current() if synced.count else None,
            "laptop_writes": laptop.WRITES,
            "rest_per_hour": result.limits.rest_per_hour,
            "rest_cap": in_minutes(result.limits.tiring),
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


def _amounts_left(snapshot: scheduler.Snapshot, actionable: set[int]) -> dict[int, Left]:
    """What is left of the steps with a unit of their own, by the part of each that can be finished now."""
    steps = {step.pk: step for step in snapshot.steps if step.amount is not None}
    found = {}
    for part in snapshot.parts:
        if part.pk in actionable and part.step_id in steps:
            left = work_left(steps[part.step_id], (p for p in snapshot.parts if p.step_id == part.step_id))
            if left is not None:
                found[part.pk] = left
    return found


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
        "step_title_length": STEP_TITLE_LENGTH,
        "waiting_for": [by_pk[need] for need in result.waiting_for.get(pk, [])],
    }
    if series.kind == Series.Kind.CHAIN:
        context |= _chain_context(series, snapshot, result)
    else:
        context |= _event_context(series, snapshot, result, now)
    return render(request, "planner/series_detail.html", context)


def _chain_context(series: Series, snapshot: scheduler.Snapshot, result: scheduler.Plan) -> dict[str, object]:
    """The steps of a chain, with what you can do to each."""
    ordered = sorted((s for s in snapshot.steps if s.series_id == series.pk), key=lambda s: s.position)
    first_open = next((s for s in ordered if s.done_at is None), None)
    next_part = scheduler.next_part_pks(snapshot).get(series.pk)  # the part that can be acted on
    # steps before this index have work done: they keep their place and nothing goes in front of them
    worked_on = {part.step_id for part in snapshot.parts if part.done_at is not None}
    floor = movable_from(ordered, worked_on)
    latest = next((s for s in reversed(ordered) if s.done_at is not None or s.pk in worked_on), None)
    due = _effective_deadlines(series, ordered)
    rows = [
        {
            "step": step,
            "placement": result.placements[step.pk],
            "is_current": step == first_open,
            "next_part": next_part if step == first_open else None,
            # only the latest finished work can be taken back: a whole step, or a part of the one under way
            "can_reopen": step == latest and step.done_at is not None,
            "reopen_part": _latest_done_part(step, snapshot) if step == latest and step.done_at is None else None,
            "length": scheduler.hm(step.length),
            "left": work_left(step, (p for p in snapshot.parts if p.step_id == step.pk))
            if step.done_at is None and step.pk in worked_on
            else None,
            "deadline": due[step.pk][0] if step.pk in due else None,
            "due": _last_day(due[step.pk][0]) if step.pk in due else None,
            "due_for": due[step.pk][1] if step.pk in due else "",
            "missed": step.pk in due and _misses(result.placements[step.pk], due[step.pk][0]),
            "own_due": _last_day(step.deadline),
            "movable": i >= floor,
        }
        for i, step in enumerate(ordered)
    ]
    return {
        "rows": rows,
        "unfinished": [row for row, step in zip(rows, ordered, strict=True) if step.done_at is None],
        "finished": [row for row, step in zip(rows, ordered, strict=True) if step.done_at is not None],
        "progress": _progress(series, ordered, result),
    }


def _latest_done_part(step: Step, snapshot: scheduler.Snapshot) -> int | None:
    done = [part for part in snapshot.parts if part.step_id == step.pk and part.done_at is not None]
    return max(done, key=lambda part: part.index).pk if done else None


def _effective_deadlines(series: Series, ordered: list[Step]) -> dict[int, tuple[datetime, str]]:
    """When each open step really has to be finished, and what asks for it: "" for its own deadline, else the chain or a
    later step that is due before that (steps are done in order, so what comes after can't wait for a later date)."""
    found = {}
    due, source = series.deadline, "the chain"
    for step in reversed(ordered):
        if step.done_at is not None:
            continue
        if step.deadline is not None and (due is None or step.deadline <= due):
            due, source = step.deadline, f"step {step.position}"
        if due is not None:
            found[step.pk] = due, "" if due == step.deadline else source
    return found


def _misses(placement: Placement, deadline: datetime) -> bool:
    """The step ends after its effective deadline, or is late for want of room."""
    return placement.late or (placement.end is not None and placement.end > deadline)


def _last_day(moment: datetime | None) -> date | None:
    """The last day there is time on before a moment: one at midnight means the end of the day before."""
    return timezone.localdate(moment - timedelta(microseconds=1)) if moment else None


def _timed(deadline: datetime) -> bool:
    """A deadline with a time of its own; one at midnight means the whole day before."""
    return timezone.localtime(deadline).time() != time()


def _gap(deadline: datetime, finish: datetime, complete: bool) -> str:
    """How far the planned finish is from the deadline, in whole days as the page shows both ("2 days late"); on the day
    of the deadline itself, and within 24 hours of a deadline with a time of its own, hours. Time to spare only when the
    finish covers all of the work (`complete`)."""
    due, end = _last_day(deadline), _last_day(finish)
    assert due is not None and end is not None
    days = (end - due).days
    count = f"{abs(days)} day{'' if abs(days) == 1 else 's'}"
    apart = abs(finish - deadline)
    hours = not days or (_timed(deadline) and apart < timedelta(days=1))
    if finish > deadline:
        return f"{scheduler.hm(apart) if hours else count} late"
    if not complete:
        return ""
    if not hours:
        return f"{count} to spare"
    return f"{scheduler.hm(apart)} to spare" if _timed(deadline) and apart else "just in time"


def _event_context(
    series: Series, snapshot: scheduler.Snapshot, result: scheduler.Plan, now: datetime
) -> dict[str, object]:
    """The next occurrences of an event, and how you changed them."""
    upcoming = [o for o in result.occurrences if o.series.pk == series.pk and o.end >= now]
    return {
        "occurrences": upcoming[:UPCOMING_OCCURRENCES],
        "skips": [
            s for s in snapshot.skips if s.series_id == series.pk and s.moved_to is None and s.original_start >= now
        ],
        "retimes": [r for r in snapshot.retimes if r.series_id == series.pk],
    }


def _progress(series: Series, ordered: list[Step], result: scheduler.Plan) -> dict[str, object]:
    """The work left of a chain, and where the plan says it finishes against its deadline."""
    left = timedelta()
    ends = []
    for step in ordered:
        placement = result.placements[step.pk]
        if placement.end is not None:
            ends.append(placement.end)
        if step.done_at is None:
            done = sum((p.end - p.start for p in placement.parts if p.done), timedelta())
            left += step.length - done
    finish = max(ends) if ends and any(step.done_at is None for step in ordered) else None
    # work without a place isn't in the finish: there may be less time to spare than it seems
    complete = not any(
        result.placements[step.pk].unplaceable or any(part.no_room for part in result.placements[step.pk].parts)
        for step in ordered
    )
    return {
        "left": scheduler.hm(left) if left else "",
        "finish": finish,
        "end": _last_day(finish),
        "due": _last_day(series.deadline),
        "missed": finish is not None and series.deadline is not None and finish > series.deadline,
        "timed": series.deadline is not None and _timed(series.deadline),
        "complete": complete,
        "gap": _gap(series.deadline, finish, complete) if series.deadline and finish else "",
    }


# --- series


@action("added a series", form=True)
def series_new(request: HttpRequest) -> HttpResponse:
    kind = Series.Kind.CHAIN if request.GET.get("kind") == "chain" else Series.Kind.SINGLE
    form = SeriesForm(request.POST or None, initial={"kind": kind} | _asked_for(request.GET))
    form.fields["priority"].disabled = True
    if request.method == "POST" and form.is_valid():
        return HttpResponseRedirect(detail_url(editing.save_series(form).pk))
    return TemplateResponse(request, "planner/series_form.html", {"form": form, "series": None})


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
    wrong = (
        (
            form.fields[name].label or name.replace("_", " ").capitalize() if name in form.fields else "",
            " ".join(map(str, errors)),
        )
        for name, errors in form.errors.items()
    )
    return HttpResponse(format_html_join("", "<p>{} {}</p>", wrong), status=422)


def _added(request: HttpRequest, series: Series, what: str) -> None:
    messages.success(request, format_html('Added <a href="{}">{}</a>.', detail_url(series.pk), what))


@action("added a series")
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


@action("edited a series", form=True)
def series_edit(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = (ImportedSeriesForm if series.imported else SeriesForm)(request.POST or None, instance=series)
    form.fields["priority"].disabled = True
    if request.method == "POST" and form.is_valid():
        return HttpResponseRedirect(detail_url(editing.save_series(form).pk))
    return TemplateResponse(request, "planner/series_form.html", {"form": form, "series": series})


@action("deleted a series")
def series_delete(request: HttpRequest, pk: int) -> HttpResponse:
    where = detail_url(pk)
    with refusals(request):
        series = get_object_or_404(Series, pk=pk)
        title = series.title
        editing.delete_series(series)
        changing(request, f"Deleted {title}")
        where = reverse("planner:series_list")
    return HttpResponseClientRedirect(where)


# --- labels


def _labels_url() -> str:
    return reverse("planner:series_list") + "?view=availability"


@action("added a label", form=True)
def label_new(request: HttpRequest) -> HttpResponse:
    form = LabelForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        editing.save_label(form)
        return HttpResponseRedirect(_labels_url())
    return TemplateResponse(request, "planner/label_form.html", {"form": form, "label": None})


@action("edited a label", form=True)
def label_edit(request: HttpRequest, pk: int) -> HttpResponse:
    label = get_object_or_404(Label, pk=pk)
    name = label.name  # (the form changes the label, also when it isn't valid)
    form = LabelForm(request.POST or None, instance=label)
    if request.method == "POST" and form.is_valid():
        editing.save_label(form)
        return HttpResponseRedirect(_labels_url())
    times = [(given, times_of(given, timezone.now())) for given in label.times.prefetch_related("retimes")]
    context = {"form": form, "label": label, "name": name, "deleting": deleting(label), "times": times}
    return TemplateResponse(request, "planner/label_form.html", context)


@action("deleted a label")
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
        context |= {"skips": ahead.order_by("original_start"), "retimes": given.retimes.all()}
    return TemplateResponse(request, "planner/label_time_form.html", context)


@action("added time to a label", form=True)
def label_time_new(request: HttpRequest, pk: int) -> HttpResponse:
    return _time_form(request, LabelTime(label=get_object_or_404(Label, pk=pk, all_time=False)))


@action("changed a label's time", form=True)
def label_time_edit(request: HttpRequest, pk: int) -> HttpResponse:
    return _time_form(request, get_object_or_404(LabelTime.objects.select_related("label"), pk=pk))


@action("deleted a label's time")
def label_time_delete(request: HttpRequest, pk: int) -> HttpResponse:
    given = get_object_or_404(LabelTime, pk=pk)
    editing.delete_label_time(given)
    return HttpResponseClientRedirect(_label_url(given.label_id))


@action("left out a label's time once")
def label_time_skip(request: HttpRequest, pk: int) -> HttpResponse:
    given = get_object_or_404(LabelTime, pk=pk)
    with refusals(request):
        editing.skip_occurrence(given, posted_occurrence(request))
    return HttpResponseRedirect(next_url(request) or _label_url(given.label_id))


@action("put a label's time back")
def label_skip_restore(request: HttpRequest, pk: int) -> HttpResponse:
    skip = get_object_or_404(LabelTimeSkip.objects.select_related("time"), pk=pk)
    editing.restore_occurrence(skip)
    return HttpResponseRedirect(next_url(request) or _label_url(skip.time.label_id))


@action("put a label's later times back")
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
            messages.warning(request, "That is not a place on the list.")
    return HttpResponseRedirect(reverse("planner:series_list") + "?view=priorities")


# --- steps and parts


@action("added a step")
def step_add(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = StepForm(request.POST)
    with refusals(request):
        if not form.is_valid():
            if form.has_error("title", "too_long"):
                raise PlannerError(" ".join(map(str, form.errors["title"])))
            for name in ("amount", "unit"):
                if name in form.errors:
                    raise PlannerError(" ".join(map(str, form.errors[name])))
            raise PlannerError("A step needs a title and a duration.")
        after = request.POST.get("after", "")
        editing.add_step(series, form, after=int(after) if after.isdecimal() else None)
    return back(request, pk)


@action("edited a step", form=True)
def step_edit(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step.objects.select_related("series"), pk=pk)
    form = StepForm(request.POST or None, instance=step)
    if request.method == "POST" and form.is_valid():
        editing.save_step(form)
        return back(request, step.series_id)
    return TemplateResponse(request, "planner/step_form.html", {"form": form, "step": step})


def _deadline_said(deadline: datetime | None) -> str:
    return "none" if deadline is None else local_clock(deadline)


@action("changed a deadline")
def step_deadline(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step, pk=pk)
    was = _deadline_said(step.deadline)
    form = StepDeadlineForm(request.POST)
    with refusals(request):
        if "clear" in request.POST:
            editing.set_deadline(step, None)
        elif form.is_valid():
            editing.set_deadline(step, form.deadline())
        else:
            raise PlannerError("Pick a day for the deadline.")
        changing(request, f"Deadline of {step.title} changed from {was} to {_deadline_said(step.deadline)}")
    return back(request, step.series_id)


@action("deleted a step")
def step_delete(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step, pk=pk)
    editing.delete_step(step)
    changing(request, f"Deleted the step {step.title}")
    return HttpResponseClientRedirect(detail_url(step.series_id))


@action("re-arranged the steps")
def step_reorder(request: HttpRequest, pk: int) -> HttpResponse:
    """Move a step to place `to` (1 is first), or one place `direction` up or down."""
    step = get_object_or_404(Step, pk=pk)
    with refusals(request):
        by = {"up": -1, "down": 1}.get(request.POST.get("direction", ""))
        if by is None:
            place = posted_int(request, "to", "That is not a place in the list.")
        else:
            place = Step.objects.filter(series=step.series_id, position__lte=step.position).count() + by
        editing.move_step_to(step, place)
    return back(request, step.series_id)


@action("moved a step")
def step_move(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step, pk=pk)
    form = MoveStepForm(request.POST)
    with refusals(request):
        if not form.is_valid():
            raise PlannerError("That is not a valid date and time.")
        when = None if "clear" in request.POST else form.cleaned_data["when"]
        if when is None and "clear" not in request.POST:
            raise PlannerError("Pick a date and time to move the step to.")
        editing.move_step(step, when)
        first = step.parts.filter(done_at__isnull=True).order_by("index").first()
        if when is not None and first is not None:
            return _follow(request, detail_url(step.series_id), first.start, in_minutes(first.length))
    return back(request, step.series_id)


@action("finished a step")
def step_done(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step.objects.select_related("series"), pk=pk)
    with refusals(request):
        done = request.POST.get("done") == "1"
        editing.set_done(step, done=done)
        changing(request, f"{'Finished' if done else 'Reopened'} {step.title}")
    return back(request, step.series_id)


@action("finished a part")
def part_done(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(PARTS, pk=pk)
    with refusals(request):
        editing.set_part_done(part, done=request.POST.get("done") == "1")
    return back(request, part.step.series_id)


@action("finished some of a part")
def part_partly_done(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(PARTS, pk=pk)
    resume = request.POST.get("resume", "")
    with refusals(request):
        if "reached" in request.POST:
            reached = posted_int(request, "reached", "Give where you are now as a whole number.")
            done = editing.set_part_amount_done(part, reached, resume, reached=True)
            said, start = f"{done.amount} {part.step.unit} ({done.minutes} min) done", done.start
            if done.finished:
                messages.info(request, f"{said}: the step is finished.")
                return back(request, part.step.series_id)
        else:
            minutes = posted_int(request, "minutes", "Give the finished minutes as a number.")
            start = editing.set_part_partly_done(part, minutes, resume)
            said = f"{minutes} min done"
        when = "has no time now" if start is None else f"continues {local_clock(start)}"
        messages.info(request, f"{said}; the rest {when}.")
    return back(request, part.step.series_id)


@action("unpinned a part")
def part_unpin(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(PARTS, pk=pk)
    editing.unpin_part(part)
    return back(request, part.step.series_id)


# --- occurrences of an event


@action("skipped an occurrence")
def occurrence_skip(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    with refusals(request):
        original = posted_occurrence(request)
        editing.skip_occurrence(series, original)
        changing(request, f"Skipped {series.title} on {local_clock(original)}")
    return back(request, pk)


@action("put an occurrence back")
def occurrence_restore(request: HttpRequest, pk: int) -> HttpResponse:
    skip = get_object_or_404(Skip.objects.select_related("series"), pk=pk)
    with refusals(request):
        editing.restore_occurrence(skip)
    return back(request, skip.series_id)


@action("put the later events back")
def retime_remove(request: HttpRequest, pk: int) -> HttpResponse:
    retime = get_object_or_404(SeriesRetime.objects.select_related("series"), pk=pk)
    with refusals(request):
        editing.remove_retime(retime)
    return back(request, retime.series_id)


# --- when and how long


@action("changed a time")
def place(request: HttpRequest) -> HttpResponse:
    """Move one block, resize it, or both: `kind` says whether `id` is a part, a time of a label or a series (these
    with the `start` of an occurrence and, when it recurs, the `scope`). `minutes` is a new length; otherwise `when_0` is the date, `when_1` the
    start time and `end`, if posted, the end time (one that is not after the start means the next day)."""
    part: StepPart | None = None
    timed: Series | LabelTime
    match request.POST.get("kind"):
        case "part":
            part = posted_object(request, PARTS)
            timed = part.step.series
        case "label":
            timed = posted_object(request, LabelTime)
        case _:
            timed = posted_object(request, Series)
    page = _label_url(timed.label_id) if isinstance(timed, LabelTime) else detail_url(timed.pk)
    with refusals(request):
        start, minutes = _posted_place(request)
        if part is not None:
            overlaps = editing.place_part(part, start, minutes)
        else:
            original, scope = posted_occurrence(request), request.POST.get("scope", "one")
            overlaps = editing.place_occurrence(timed, original, start, minutes, scope)
        warn_overlaps(request, overlaps)
        name = timed.label.name if isinstance(timed, LabelTime) else timed.title
        if part is not None:
            name = part.step.title
        changing(
            request, f"{name} moved to {local_clock(start)}" if start is not None else f"{name} set to {minutes} min"
        )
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
    if "minutes" in request.POST:
        return None, posted_int(request, "minutes", "That is not a length.")
    form = MoveStepForm(request.POST)
    start: datetime | None = form.cleaned_data["when"] if form.is_valid() else None
    if "end" not in request.POST:
        if start is None:
            raise PlannerError("Pick a date and a time.")
        return start, None
    try:
        end_time = time.fromisoformat(request.POST["end"])
    except ValueError:
        end_time = None
    if start is None or end_time is None:
        raise PlannerError("Pick a date, a start time and an end time.")
    end = datetime.combine(timezone.localtime(start).date(), end_time, tzinfo=timezone.get_current_timezone())
    return start, in_minutes((end if end > start else end + timedelta(days=1)) - start)


@action("changed a day's budget")
def day_budget(request: HttpRequest) -> HttpResponse:
    """Give one day (`date`) a daily budget of its own (`minutes`), or the usual one back (`usual`)."""
    with refusals(request):
        try:
            day = date.fromisoformat(request.POST.get("date", ""))
        except ValueError:
            raise PlannerError("That is not a day.") from None
        minutes = (
            None if "usual" in request.POST else posted_int(request, "minutes", "That is not a number of minutes.")
        )
        usual = config.values()["max_daily_minutes"]
        own = DayBudget.objects.filter(date=day).values_list("minutes", flat=True).first()
        editing.set_day_budget(day, minutes)
        was, now = own if own is not None else usual, minutes if minutes is not None else usual
        changing(request, f"{day:%A}’s budget changed from {was} to {now} min")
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
            messages.warning(request, "Check the working hours for this day before taking it off.")
        else:
            for item in hours:
                LabelTimeSkip.objects.update_or_create(
                    time=item.time, original_start=item.key, defaults={"moved_to": None}
                )
            scheduler.replan()
    return back(request)


# --- the planner as a whole


@action("changed the settings", form=True)
def settings_page(request: HttpRequest) -> HttpResponse:
    stored = config.values()
    form = SettingsForm(request.POST or None, initial=stored)
    if request.method == "POST" and form.is_valid():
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
            changing(request, "; ".join(altered))
        messages.success(request, "Settings saved and the plan updated.")
        return HttpResponseRedirect(reverse("planner:settings"))
    rows = [
        {"definition": d, "field": form[d.key], "value": stored[d.key], "changed": stored[d.key] != d.default}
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
            "looks": [
                {"name": d.key.removeprefix(config.LOOK), "field": form[d.key], "definition": d} for d in config.LOOKS
            ],
            "look": config.look(),
            "presets": config.PRESETS,
            "samples": _samples(),
            "clouds_week": _clouds_week(timezone.localdate()),
            "form": form,
            "google": google,
            "work": _work_context(labels),
        },
    )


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
    connected = laptop.current()
    return {
        "configured": True,
        "calendar": django_settings.GOOGLE_WORK_CALENDAR_ID,
        "series": series,
        "read_at": work.read_at,
        "ahead": sum(end > now for _, end in work.busy),
        "laptop": connected,
        "outdated": connected is not None and 0 < connected.version < laptop.VERSION,
        "named": laptop.named(work, now),
        "assistant_reads": config.assistant_reads_meetings(),
        "warning": work.warning(now),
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
        messages.warning(request, "That is not one of your labels.")
    return HttpResponseRedirect(reverse("planner:settings") + "#google")


@action("changed what the assistant may read")
def meeting_titles(request: HttpRequest) -> HttpResponse:
    """Whether the assistant sees what your work meetings are called, or only that you are busy."""
    allowed = "allowed" in request.POST
    config.set_assistant_reads_meetings(allowed)
    changing(request, f"The assistant {'may read' if allowed else "doesn't see"} the titles of your work meetings")
    return HttpResponseRedirect(reverse("planner:settings") + "#laptop")


@require_POST
@never_cache
def laptop_connect(request: HttpRequest) -> HttpResponse:
    """The command that installs the app on your work laptop, with a new key in it: shown this once."""
    if not work_calendar.configured():
        messages.warning(request, "There is no work calendar: set GOOGLE_WORK_CALENDAR_ID first.")
        return HttpResponseRedirect(reverse("planner:settings") + "#google")
    assert request.user.is_authenticated  # (`LoginRequiredMiddleware`)
    key = laptop.connect(request.user)
    script = request.build_absolute_uri(reverse("planner:laptop_installer"))
    command = f"curl -fsSL -H 'Authorization: Bearer {key}' '{script}' | bash"
    return render(request, "planner/laptop.html", {"command": command})


@require_POST
def laptop_disconnect(request: HttpRequest) -> HttpResponse:
    laptop.disconnect()
    messages.success(request, "The work laptop is disconnected, and the titles and locations it sent are deleted.")
    return HttpResponseRedirect(reverse("planner:settings") + "#laptop")


@require_POST
def work_refusal_seen(request: HttpRequest, pk: int) -> HttpResponse:
    """You read why a change in your work calendar wasn't followed."""
    WorkBlock.objects.filter(pk=pk).update(refused="")
    return back(request)


@action("used time you had kept free")
def kept_free_release(request: HttpRequest) -> HttpResponse:
    """Let projects have the time again that you cleared in your work calendar."""
    with refusals(request):
        start = posted_occurrence(request)
        if not KeptFree.objects.filter(start__lte=start, end__gt=start).delete()[0]:
            raise PlannerError("That time isn't kept free any more.")
        scheduler.replan()
    return back(request)


def _no_such_key() -> HttpResponse:
    said = "Babylon doesn't know this key: connect the laptop again in the planner's settings."
    return JsonResponse({"error": said}, status=401, headers={"WWW-Authenticate": "Bearer"})


@login_not_required
@require_GET
@never_cache
def laptop_installer(request: HttpRequest) -> HttpResponse:
    found = laptop.with_key(request.headers.get("Authorization", ""))
    if found is None:
        return _no_such_key()
    address = request.build_absolute_uri(reverse("planner:laptop_report"))
    return HttpResponse(laptop.installer(found[1], address), content_type="text/x-shellscript; charset=utf-8")


@login_not_required
@csrf_exempt
@require_POST
def laptop_report(request: HttpRequest) -> HttpResponse:
    """What the app on your work laptop sends. Only its key is accepted, never a session, so there is no CSRF to guard
    against."""
    found = laptop.with_key(request.headers.get("Authorization", ""))
    if found is None:
        return _no_such_key()
    try:
        report = laptop.Report.model_validate_json(request.body)
    except ValidationError as error:
        return JsonResponse({"error": f"{error.error_count()} mistakes in the report"}, status=400)
    laptop.store(found[0], report)
    return JsonResponse({"received": len(report.events)} | laptop.answer(found[0], report))


@require_POST
@reports_changes
def google_sync_now(request: HttpRequest) -> HttpResponse:
    """Read Google Calendar now instead of at the next background sync (not undoable: Google owns it)."""
    results = google_sync.sync_all()
    if not results:
        messages.warning(request, "Google Calendar is not configured.")
    for result in results:
        (messages.warning if result.error else messages.success)(request, str(result))
    return HttpResponseRedirect(reverse("planner:settings") + "#google")


@require_POST
@reports_changes
def undo(request: HttpRequest) -> HttpResponse:
    """Undo the latest change (`revision`, when it comes from a button, must still be the latest)."""
    with refusals(request):
        revision = posted_int(request, "revision", "That is not a change.") if request.POST.get("revision") else None
        changing(request, f"Undid: {history.undo(revision)}")
    return back(request)
