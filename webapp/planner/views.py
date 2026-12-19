from datetime import date, datetime, time, timedelta

from django.conf import settings as django_settings
from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django_htmx.http import HttpResponseClientRedirect

from .actions import (
    action,
    back,
    detail_url,
    posted_int,
    posted_object,
    posted_occurrence,
    refusals,
    reports_moves,
    warn_overlaps,
)
from .forms import ImportedSeriesForm, MoveStepForm, SeriesForm, SettingsForm, StepForm
from .models import Series, SeriesRetime, Skip, Step, StepPart
from .services import config, editing, google_sync, history, priorities, scheduler
from .services.editing import PlannerError
from .services.overview import movable_from, standings
from .services.weekview import build_week, monday_of
from .solver import in_minutes

UPCOMING_OCCURRENCES = 10
PARTS = StepPart.objects.select_related("step__series")


# --- pages


def series_list(request: HttpRequest) -> HttpResponse:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)

    def reason(step: Step) -> str:
        return result.placements[step.pk].reason

    overview = [
        {
            "series": s.series,
            "steps": s.steps,
            "done": s.done,
            "next": s.next,
            "waiting_for": s.waiting_for,
            "late": bool(s.late),
            "late_notes": " ".join(
                [*(f"{step.title}: {reason(step)}." for step in s.late if reason(step))]
                + result.notes.get(s.series.pk, [])
            ),
            "cannot": "; ".join(
                f"{step.title}: {reason(step)}" if reason(step) else step.title for step in s.unplaceable
            )
            or None,
        }
        for s in standings(snapshot, result, now)
    ]
    return render(request, "planner/series_list.html", {"overview": overview})


def week(request: HttpRequest) -> HttpResponse:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    try:
        wanted = date.fromisoformat(request.GET.get("start", ""))
    except ValueError:
        wanted = timezone.localdate(now)
    movable = scheduler.movable_part_pks(snapshot)
    grid = build_week(
        result.occurrences,
        monday_of(wanted),
        now,
        timezone.get_current_timezone(),
        movable,
        result.limits,
    )
    return render(
        request,
        "planner/week.html",
        {
            "week": grid,
            "this_week": monday_of(timezone.localdate(now)),
            "now": now,
            "actionable": set(scheduler.next_part_pks(snapshot).values()),
            "movable": movable,
            "rest_per_hour": result.limits.rest_per_hour,
            "rest_cap": in_minutes(result.limits.block or result.limits.full_block),
        },
    )


def series_detail(request: HttpRequest, pk: int) -> HttpResponse:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    by_pk = {s.pk: s for s in snapshot.series}
    if pk not in by_pk:
        raise Http404("No such series")
    series = by_pk[pk]
    context = {
        "series": series,
        "step_form": StepForm(),
        "waiting_for": [by_pk[need] for need in result.waiting_for.get(pk, [])],
        "notes": result.notes.get(pk, []),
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
    floor = movable_from(ordered, {part.step_id for part in snapshot.parts if part.done_at is not None})
    rows = [
        {
            "step": step,
            "placement": result.placements[step.pk],
            "next_part": next_part if step == first_open else None,
            "length": scheduler.hm(step.length),
            "movable": i >= floor,
            "can_up": i > floor,
            "can_down": floor <= i < len(ordered) - 1,
        }
        for i, step in enumerate(ordered)
    ]
    places = ordered[max(floor - 1, 0) :]  # "after step N" choices
    return {"rows": rows, "places": places, "progress": _progress(ordered, result)}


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


def _progress(ordered: list[Step], result: scheduler.Plan) -> dict[str, object]:
    """How far a chain has got: steps done, work left, and where the plan says it finishes."""
    left = timedelta()
    ends = []
    for step in ordered:
        placement = result.placements[step.pk]
        if placement.end is not None:
            ends.append(placement.end)
        if step.done_at is None:
            done = sum((p.end - p.start for p in placement.parts if p.done), timedelta())
            left += step.length - done
    finished = sum(1 for step in ordered if step.done_at is not None)
    return {
        "done": finished,
        "total": len(ordered),
        "percent": round(100 * finished / len(ordered)) if ordered else 0,
        "left": scheduler.hm(left) if left else "",
        "finish": max(ends) if ends and finished < len(ordered) else None,
        "late": any(result.placements[step.pk].late for step in ordered),
    }


# --- series


@action("added a series", form=True)
def series_new(request: HttpRequest) -> HttpResponse:
    form = SeriesForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        return HttpResponseRedirect(detail_url(editing.save_series(form).pk))
    return render(request, "planner/series_form.html", {"form": form, "series": None})


@action("edited a series", form=True)
def series_edit(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = (ImportedSeriesForm if series.imported else SeriesForm)(request.POST or None, instance=series)
    if request.method == "POST" and form.is_valid():
        return HttpResponseRedirect(detail_url(editing.save_series(form).pk))
    return render(request, "planner/series_form.html", {"form": form, "series": series})


@action("deleted a series")
def series_delete(request: HttpRequest, pk: int) -> HttpResponse:
    where = detail_url(pk)
    with refusals(request):
        editing.delete_series(get_object_or_404(Series, pk=pk))
        where = reverse("planner:series_list")
    return HttpResponseClientRedirect(where)


@action("changed the priorities", form=True)
def priorities_page(request: HttpRequest) -> HttpResponse:
    """Where the priority rows are posted. They live on the settings page, so a GET goes there."""
    if request.method == "POST":
        series = posted_object(request, Series, "series")
        kind = "join" if request.POST.get("join") else "gap"
        try:
            priorities.place(series, **{kind: int(request.POST.get(kind, ""))})
        except ValueError:
            messages.warning(request, "That is not a place on the list.")
    return HttpResponseRedirect(reverse("planner:settings") + "#priorities")


# --- steps and parts


@action("added a step")
def step_add(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = StepForm(request.POST)
    with refusals(request):
        if not form.is_valid():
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
    return render(request, "planner/step_form.html", {"form": form, "step": step})


@action("deleted a step")
def step_delete(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step, pk=pk)
    editing.delete_step(step)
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
    return back(request, step.series_id)


@action("finished a step")
def step_done(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step.objects.select_related("series"), pk=pk)
    with refusals(request):
        editing.set_done(step, done=request.POST.get("done") == "1")
    return back(request, step.series_id)


@action("finished a part")
def part_done(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(PARTS, pk=pk)
    with refusals(request):
        editing.set_part_done(part, done=request.POST.get("done") == "1")
    return back(request, part.step.series_id)


@action("moved a part")
def part_time(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(PARTS, pk=pk)
    with refusals(request):
        start = _posted_when(request, "Pick a date and a time to set.")
        warn_overlaps(request, editing.set_part_time(part, start))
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
        editing.skip_occurrence(series, posted_occurrence(request))
    return back(request, pk)


@action("moved an occurrence")
def occurrence_move(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    with refusals(request):
        original = posted_occurrence(request)
        start = _posted_when(request, "Pick a date and a time to move it to.")
        warn_overlaps(request, editing.retime_start(series, original, start, _posted_scope(request)))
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


# --- blocks of the week: `kind` says whether `id` is a step or a part, or a series (with the `start` of an occurrence)


@action("postponed something")
def postpone(request: HttpRequest) -> HttpResponse:
    """Push a step, or one occurrence of an event, to later: `how` is hour, tomorrow or week."""
    how = request.POST.get("how", "")
    if request.POST.get("kind") == "step":
        step = posted_object(request, Step.objects.select_related("series"))
        with refusals(request):
            editing.postpone_step(step, how)
        return back(request, step.series_id)
    series = posted_object(request, Series)
    with refusals(request):
        warn_overlaps(request, editing.postpone_occurrence(series, posted_occurrence(request), how))
    return back(request, series.pk)


@action("resized something")
def resize(request: HttpRequest) -> HttpResponse:
    """Change how long one block lasts: `minutes` is the new length."""
    series_id = None
    with refusals(request):
        minutes = posted_int(request, "minutes", "That is not a length.")
        if request.POST.get("kind") == "part":
            part = posted_object(request, PARTS)
            series_id = part.step.series_id
            overlaps = editing.resize_part(part, minutes)
        else:
            series = posted_object(request, Series)
            series_id = series.pk
            overlaps = editing.retime_length(series, posted_occurrence(request), minutes, _posted_scope(request))
        warn_overlaps(request, overlaps)
    return back(request, series_id)


@action("rescheduled something")
def reschedule(request: HttpRequest) -> HttpResponse:
    """Set when one block starts and ends: `when_0` is the date, `when_1` the start time and `end` the end time (an end
    that is not after the start means the next day)."""
    series_id = None
    with refusals(request):
        start, end = _posted_span(request)
        if request.POST.get("kind") == "part":
            part = posted_object(request, PARTS)
            series_id = part.step.series_id
            overlaps = editing.place_part(part, start, end)
        else:
            series = posted_object(request, Series)
            series_id = series.pk
            overlaps = editing.retime(series, posted_occurrence(request), start, end, _posted_scope(request))
        warn_overlaps(request, overlaps)
    return back(request, series_id)


def _posted_when(request: HttpRequest, missing: str) -> datetime:
    form = MoveStepForm(request.POST)
    if not form.is_valid() or form.cleaned_data["when"] is None:
        raise PlannerError(missing)
    when: datetime = form.cleaned_data["when"]
    return when


def _posted_scope(request: HttpRequest) -> str:
    return request.POST.get("scope", "one")


def _posted_span(request: HttpRequest) -> tuple[datetime, datetime]:
    missing = "Pick a date, a start time and an end time."
    start = _posted_when(request, missing)
    try:
        end_time = time.fromisoformat(request.POST.get("end", ""))
    except ValueError:
        raise PlannerError(missing) from None
    end = datetime.combine(timezone.localtime(start).date(), end_time, tzinfo=timezone.get_current_timezone())
    return start, end if end > start else end + timedelta(days=1)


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
        messages.success(request, "Settings saved and the plan updated.")
        return HttpResponseRedirect(reverse("planner:settings"))
    rows = [
        {"definition": d, "field": form[d.key], "value": stored[d.key], "changed": stored[d.key] != d.default}
        for d in config.definitions()
    ]
    levels = priorities.levels()
    shown = [{"index": i, "level": len(levels) - i, "series": row} for i, row in enumerate(levels)]
    google = {
        "configured": google_sync.configured(),
        "calendar": django_settings.GOOGLE_CALENDAR_ID,
        "service_account": google_sync.service_account_email(),
        "state": google_sync.state(),
        "imported": Series.objects.filter(google_event_id__isnull=False).count(),
    }
    return render(
        request,
        "planner/settings.html",
        {"rows": rows, "form": form, "levels": shown, "levels_end": len(levels), "google": google},
    )


@require_POST
@reports_moves
def google_sync_now(request: HttpRequest) -> HttpResponse:
    """Import from Google Calendar now instead of at the next background sync (not undoable: Google owns it)."""
    result = google_sync.sync()
    (messages.warning if result.error else messages.success)(request, str(result))
    return HttpResponseRedirect(reverse("planner:settings") + "#google")


@require_POST
@reports_moves
def undo(request: HttpRequest) -> HttpResponse:
    """Undo the latest change (`revision`, when it comes from a button, must still be the latest)."""
    with refusals(request):
        revision = posted_int(request, "revision", "That is not a change.") if request.POST.get("revision") else None
        messages.info(request, f"Undid: {history.undo(revision)}.")
    return back(request)
