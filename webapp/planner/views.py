from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from functools import wraps

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods
from django_htmx.http import HttpResponseClientRedirect

from .forms import MoveStepForm, SeriesForm, SettingsForm, StepForm
from .models import Series, Skip, Step, StepPart
from .services import config, editing, history, priorities, scheduler
from .services.editing import PlannerError
from .services.scheduler import Occurrence
from .services.weekview import build_week, monday_of

AGENDA_DAYS = 14
UPCOMING_OCCURRENCES = 10


SHOWN_MOVES = 4


def _describe_moves(moves: list[scheduler.Moved]) -> str | None:
    """ "Plan updated: 3 steps moved: Driving – 2. Ch7 Thu 19:00 → Fri 18:30; …", or None if nothing moved."""

    def when(moment: datetime | None) -> str:
        if moment is None:
            return "no time"
        local = timezone.localtime(moment)
        return f"{local:%a} {local.day} {local:%b} {local:%H:%M}"

    unique = {move.step_pk: move for move in moves}  # a step moved twice in one action counts once, from where it began
    first_seen: dict[int, datetime | None] = {}
    for move in moves:
        first_seen.setdefault(move.step_pk, move.before)
    shown = [
        scheduler.Moved(m.step_pk, m.label, first_seen[m.step_pk], m.after)
        for m in unique.values()
        if first_seen[m.step_pk] is not None and first_seen[m.step_pk] != m.after  # a new step isn't a move
    ]
    if not shown:
        return None
    parts = [f"{m.label} {when(m.before)} \u2192 {when(m.after)}" for m in shown[:SHOWN_MOVES]]
    more = f"; and {len(shown) - SHOWN_MOVES} more" if len(shown) > SHOWN_MOVES else ""
    plural = "s" if len(shown) != 1 else ""
    return f"Plan updated: {len(shown)} step{plural} moved: {'; '.join(parts)}{more}."


def reports_moves(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """After an action, tell which steps the re-plan moved."""

    @wraps(view)
    def wrapper(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        with scheduler.record_moves() as moves:
            response = view(request, *args, **kwargs)
        summary = _describe_moves(moves)
        if summary:
            messages.info(request, summary)
        return response

    return wrapper


def undoable(label: str) -> Callable[[Callable[..., HttpResponse]], Callable[..., HttpResponse]]:
    """Make a change you can undo: what you had before is kept, and the page gets an Undo button."""

    def decorate(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
            if request.method != "POST":
                return view(request, *args, **kwargs)
            before = history.capture()
            response = view(request, *args, **kwargs)
            revision = history.record_if_changed(label, before)
            if revision is not None:
                where = response.get("Location", "")
                messages.info(
                    request,
                    format_html(
                        '{}. <form method="post" action="{}" class="undo-form">'
                        '<input type="hidden" name="csrfmiddlewaretoken" value="{}" />'
                        '<input type="hidden" name="revision" value="{}" />'
                        '<input type="hidden" name="next" value="{}" />'
                        '<button type="submit" class="btn btn-link btn-sm p-0">Undo</button></form>',
                        label.capitalize(),
                        reverse("planner:undo"),
                        get_token(request),
                        revision.pk,
                        where if where.startswith("/planner/") else "",
                    ),
                )
            return response

        return wrapper

    return decorate


def _detail_url(series_id: int) -> str:
    return reverse("planner:series_detail", args=(series_id,))


def _next_url(request: HttpRequest) -> str | None:
    """Where a form says to go back to (`next`): only a path inside the planner, never another site."""
    wanted = request.POST.get("next", "")
    if wanted.startswith("/planner/") and url_has_allowed_host_and_scheme(wanted, allowed_hosts={request.get_host()}):
        return wanted
    return None


def _back_to(request: HttpRequest, series_id: int, error: PlannerError | None = None) -> HttpResponse:
    """Back to the page the action was made on (`next`), else to the series page."""
    if error is not None:
        messages.warning(request, str(error))
    return HttpResponseRedirect(_next_url(request) or _detail_url(series_id))


def _today_card(result: scheduler.Plan, actionable: set[int], now: datetime) -> dict[str, object]:
    """What is going on now: parts under way (or committed and overdue), what comes next, the energy left today."""
    today = timezone.localdate(now)
    in_progress = [
        o
        for o in result.occurrences
        if o.part_pk in actionable and not o.done and (o.start <= now < o.end or (o.committed and o.end <= now))
    ]
    next_up = [
        o
        for o in result.occurrences
        if not o.suppressed and not o.done and o.start > now and timezone.localdate(o.start) == today
    ][:3]
    energy = None
    budget = result.limits.daily
    if budget is not None:
        used = sum(
            (
                o.end - o.start
                for o in result.occurrences
                if o.series.draining and o.step and not o.suppressed and timezone.localdate(o.start) == today
            ),
            timedelta(),
        )
        energy = {
            "used": scheduler.hm(used),
            "budget": scheduler.hm(budget),
            "left": scheduler.hm(max(timedelta(), budget - used)),
            "percent": min(100, round(100 * used / budget)),
        }
    return {
        "in_progress": in_progress,
        "next_up": next_up,
        "energy": energy,
        "late": len(result.late),
        "unplaceable": len(result.unplaceable),
    }


def agenda(request: HttpRequest) -> HttpResponse:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    today = timezone.localdate(now)
    last = today + timedelta(days=AGENDA_DAYS)
    days: dict[date, list[Occurrence]] = {}
    for occurrence in result.occurrences:
        day = timezone.localdate(occurrence.start)
        if today <= day < last:
            days.setdefault(day, []).append(occurrence)
    done: dict[int, int] = {}
    total: dict[int, int] = {}
    for step in snapshot.steps:
        total[step.series_id] = total.get(step.series_id, 0) + 1
        done[step.series_id] = done.get(step.series_id, 0) + (step.done_at is not None)
    titles = {s.pk: s.title for s in snapshot.series}
    overview = [
        {
            "series": s,
            "steps": total.get(s.pk, 0),
            "done": done.get(s.pk, 0),
            "waiting_for": [titles[pk] for pk in result.waiting_for.get(s.pk, [])],
        }
        for s in snapshot.series
    ]
    actionable = set(scheduler.next_part_pks(snapshot).values())
    return render(
        request,
        "planner/agenda.html",
        {
            "now": now,
            "today_date": today,
            "actionable": actionable,
            "movable": scheduler.movable_part_pks(snapshot),
            "today": _today_card(result, actionable, now),
            "days": days.items(),
            "unplaceable": [{"step": s, "reason": result.placements[s.pk].reason} for s in result.unplaceable],
            "late": result.late,
            "late_notes": [
                {"pk": pk, "title": titles[pk], "notes": notes} for pk, notes in result.notes.items() if pk in titles
            ],
            "overview": overview,
        },
    )


def week(request: HttpRequest) -> HttpResponse:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    try:
        wanted = date.fromisoformat(request.GET.get("start", ""))
    except ValueError:
        wanted = timezone.localdate(now)
    grid = build_week(
        result.occurrences,
        monday_of(wanted),
        now,
        timezone.get_current_timezone(),
        scheduler.movable_part_pks(snapshot),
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
            "movable": scheduler.movable_part_pks(snapshot),
            "rest_per_hour": result.limits.rest_per_hour,
            "rest_cap": round((result.limits.block or result.limits.full_block).total_seconds() / 60),
        },
    )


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


def series_detail(request: HttpRequest, pk: int) -> HttpResponse:
    now = timezone.now()
    snapshot, result = scheduler.current_synced(now)
    series = next((s for s in snapshot.series if s.pk == pk), None)
    if series is None:
        raise Http404("No such series")
    titles = {s.pk: s for s in snapshot.series}
    context: dict[str, object] = {
        "series": series,
        "step_form": StepForm(),
        "waiting_for": [titles[pk] for pk in result.waiting_for.get(pk, [])],
        "notes": result.notes.get(pk, []),
    }
    if series.kind == Series.Kind.CHAIN:
        ordered = sorted((s for s in snapshot.steps if s.series_id == pk), key=lambda s: s.position)
        first_open = next((s for s in ordered if s.done_at is None), None)
        next_part = scheduler.next_part_pks(snapshot).get(pk)  # the part that can be acted on
        with_finished_parts = {part.step_id for part in snapshot.parts if part.done_at is not None}
        floor = 1 + max(
            (i for i, step in enumerate(ordered) if step.done_at is not None or step.pk in with_finished_parts),
            default=-1,
        )  # steps before this index have work done: they keep their place and nothing goes in front of them
        context["rows"] = [
            {
                "step": step,
                "placement": result.placements[step.pk],
                "next_part": next_part if step == first_open else None,
                "length": scheduler.hm(step.length),
                "movable": i >= floor,
                "can_up": i > floor,
                "can_down": i >= floor and i < len(ordered) - 1,
            }
            for i, step in enumerate(ordered)
        ]
        context["places"] = [step for i, step in enumerate(ordered) if i + 1 >= floor]  # "after step N" choices
        context["progress"] = _progress(ordered, result)
    else:
        mine = [o for o in result.occurrences if o.series.pk == pk and o.end >= now]
        context["occurrences"] = mine[:UPCOMING_OCCURRENCES]
        context["skips"] = [
            s for s in snapshot.skips if s.series_id == pk and s.moved_to is None and s.original_start >= now
        ]
    return render(request, "planner/series_detail.html", context)


@require_http_methods(["GET", "POST"])
@reports_moves
@undoable("added a series")
def series_new(request: HttpRequest) -> HttpResponse:
    form = SeriesForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        return HttpResponseRedirect(_detail_url(editing.save_series(form).pk))
    return render(request, "planner/series_form.html", {"form": form, "series": None})


@require_http_methods(["GET", "POST"])
@reports_moves
@undoable("edited a series")
def series_edit(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = SeriesForm(request.POST or None, instance=series)
    if request.method == "POST" and form.is_valid():
        return HttpResponseRedirect(_detail_url(editing.save_series(form).pk))
    return render(request, "planner/series_form.html", {"form": form, "series": series})


@require_http_methods(["POST"])
@reports_moves
@undoable("deleted a series")
def series_delete(request: HttpRequest, pk: int) -> HttpResponse:
    editing.delete_series(get_object_or_404(Series, pk=pk))
    return HttpResponseClientRedirect(reverse("planner:agenda"))


@require_http_methods(["POST"])
@reports_moves
@undoable("added a step")
def step_add(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = StepForm(request.POST)
    try:
        if form.is_valid():
            after = request.POST.get("after", "")
            editing.add_step(series, form, after=int(after) if after.isdigit() else None)
        else:
            messages.warning(request, "A step needs a title and a duration.")
    except PlannerError as error:
        return _back_to(request, pk, error)
    return _back_to(request, pk)


@require_http_methods(["GET", "POST"])
@reports_moves
@undoable("edited a step")
def step_edit(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step.objects.select_related("series"), pk=pk)
    form = StepForm(request.POST or None, instance=step)
    if request.method == "POST" and form.is_valid():
        editing.save_step(form)
        return _back_to(request, step.series_id)
    return render(request, "planner/step_form.html", {"form": form, "step": step})


@require_http_methods(["POST"])
@reports_moves
@undoable("deleted a step")
def step_delete(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step, pk=pk)
    editing.delete_step(step)
    return HttpResponseClientRedirect(_detail_url(step.series_id))


@require_http_methods(["POST"])
@reports_moves
@undoable("re-arranged the steps")
def step_reorder(request: HttpRequest, pk: int) -> HttpResponse:
    """Move a step to place `to` (1 is first), or one place `direction` up or down."""
    step = get_object_or_404(Step, pk=pk)
    try:
        if request.POST.get("direction") in ("up", "down"):
            ordered = list(Step.objects.filter(series=step.series_id).order_by("position"))
            here = next(i for i, other in enumerate(ordered) if other.pk == step.pk)
            place = here + 1 + (-1 if request.POST["direction"] == "up" else 1)
        else:
            place = int(request.POST.get("to", ""))
        editing.move_step_to(step, place)
    except ValueError:
        messages.warning(request, "That is not a place in the list.")
    except PlannerError as error:
        return _back_to(request, step.series_id, error)
    return _back_to(request, step.series_id)


@require_http_methods(["POST"])
@reports_moves
@undoable("finished a step")
def step_done(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step.objects.select_related("series"), pk=pk)
    try:
        editing.set_done(step, done=request.POST.get("done") == "1")
    except PlannerError as error:
        return _back_to(request, step.series_id, error)
    return _back_to(request, step.series_id)


@require_http_methods(["POST"])
@reports_moves
@undoable("finished a part")
def part_done(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(StepPart.objects.select_related("step__series"), pk=pk)
    try:
        editing.set_part_done(part, done=request.POST.get("done") == "1")
    except PlannerError as error:
        return _back_to(request, part.step.series_id, error)
    return _back_to(request, part.step.series_id)


@require_http_methods(["POST"])
@reports_moves
@undoable("changed what is held")
def part_commit(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(StepPart.objects.select_related("step__series"), pk=pk)
    try:
        editing.set_part_committed(part, committed=request.POST.get("commit") == "1")
    except PlannerError as error:
        return _back_to(request, part.step.series_id, error)
    return _back_to(request, part.step.series_id)


@require_http_methods(["POST"])
@reports_moves
@undoable("started a part")
def part_start(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(StepPart.objects.select_related("step__series"), pk=pk)
    try:
        overlaps = editing.start_part(part)
    except PlannerError as error:
        return _back_to(request, part.step.series_id, error)
    if overlaps:
        messages.warning(request, f"It overrides {', '.join(overlaps)} there.")
    return _back_to(request, part.step.series_id)


@require_http_methods(["POST"])
@reports_moves
@undoable("postponed something")
def postpone(request: HttpRequest) -> HttpResponse:
    """Push a step, or one occurrence of an event, to later: `kind` is step or occurrence, `how` hour/tomorrow/week."""
    how = request.POST.get("how", "")
    if request.POST.get("kind") == "step":
        step = get_object_or_404(Step.objects.select_related("series"), pk=request.POST.get("id") or 0)
        try:
            editing.postpone_step(step, how)
        except PlannerError as error:
            return _back_to(request, step.series_id, error)
        return _back_to(request, step.series_id)
    series = get_object_or_404(Series, pk=request.POST.get("id") or 0)
    try:
        original = datetime.fromisoformat(request.POST.get("start", ""))
        if original.tzinfo is None:
            raise ValueError("naive")  # noqa: TRY301
        overlaps = editing.postpone_occurrence(series, original, how)
    except ValueError:
        messages.warning(request, "No such occurrence.")
    except PlannerError as error:
        return _back_to(request, series.pk, error)
    else:
        if overlaps:
            messages.warning(request, f"It overrides {', '.join(overlaps)} there.")
    return _back_to(request, series.pk)


@require_http_methods(["GET", "POST"])
@reports_moves
@undoable("changed the priorities")
def priorities_page(request: HttpRequest) -> HttpResponse:
    """Where the priority rows are posted. They live on the settings page, so a GET goes there."""
    where = reverse("planner:settings") + "#priorities"
    if request.method == "POST":
        series = get_object_or_404(Series, pk=request.POST.get("series") or 0)
        try:
            if request.POST.get("join", "") != "":
                priorities.place(series, join=int(request.POST["join"]))
            else:
                priorities.place(series, gap=int(request.POST["gap"]))
        except ValueError, KeyError:
            messages.warning(request, "That is not a place on the list.")
    return HttpResponseRedirect(where)


@require_http_methods(["GET", "POST"])
@reports_moves
@undoable("changed the settings")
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
    return render(
        request,
        "planner/settings.html",
        {"rows": rows, "form": form, "levels": shown, "levels_end": len(levels)},
    )


@require_http_methods(["POST"])
@reports_moves
@undoable("moved a part")
def part_time(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(StepPart.objects.select_related("step__series"), pk=pk)
    form = MoveStepForm(request.POST)
    if not form.is_valid() or form.cleaned_data["when"] is None:
        messages.warning(request, "Pick a date and a time to set.")
        return _back_to(request, part.step.series_id)
    try:
        overlaps = editing.set_part_time(part, form.cleaned_data["when"])
    except PlannerError as error:
        return _back_to(request, part.step.series_id, error)
    if overlaps:
        messages.warning(request, f"It overrides {', '.join(overlaps)} there.")
    return _back_to(request, part.step.series_id)


@require_http_methods(["POST"])
@reports_moves
@undoable("moved a step")
def step_move(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step, pk=pk)
    form = MoveStepForm(request.POST)
    if not form.is_valid():
        messages.warning(request, "That is not a valid date and time.")
        return _back_to(request, step.series_id)
    when = None if "clear" in request.POST else form.cleaned_data["when"]
    if when is None and "clear" not in request.POST:
        messages.warning(request, "Pick a date and time to move the step to.")
        return _back_to(request, step.series_id)
    try:
        editing.move_step(step, when)
    except PlannerError as error:
        return _back_to(request, step.series_id, error)
    return _back_to(request, step.series_id)


@require_http_methods(["POST"])
@reports_moves
@undoable("skipped an occurrence")
def occurrence_skip(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    try:
        start = datetime.fromisoformat(request.POST.get("start", ""))
        if start.tzinfo is None:
            raise ValueError("naive")  # noqa: TRY301
        editing.skip_occurrence(series, start)
    except ValueError:
        messages.warning(request, "No such occurrence.")
    except PlannerError as error:
        return _back_to(request, pk, error)
    return _back_to(request, pk)


@require_http_methods(["POST"])
@reports_moves
@undoable("moved an occurrence")
def occurrence_move(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = MoveStepForm(request.POST)
    try:
        original = datetime.fromisoformat(request.POST.get("start", ""))
        if original.tzinfo is None:
            raise ValueError("naive")  # noqa: TRY301
        if not form.is_valid() or form.cleaned_data["when"] is None:
            messages.warning(request, "Pick a date and a time to move it to.")
            return _back_to(request, pk)
        overlaps = editing.move_occurrence(series, original, form.cleaned_data["when"])
    except ValueError:
        messages.warning(request, "No such occurrence.")
    except PlannerError as error:
        return _back_to(request, pk, error)
    else:
        if overlaps:
            messages.warning(request, f"It overrides {', '.join(overlaps)} there.")
    return _back_to(request, pk)


@require_http_methods(["POST"])
@reports_moves
@undoable("resized something")
def resize(request: HttpRequest) -> HttpResponse:
    """Change how long one block lasts: `kind` is part or occurrence, `minutes` the new length."""
    here = _next_url(request) or reverse("planner:agenda")
    try:
        minutes = int(request.POST.get("minutes", ""))
    except ValueError:
        messages.warning(request, "That is not a length.")
        return HttpResponseRedirect(here)
    if request.POST.get("kind") == "part":
        part = get_object_or_404(StepPart.objects.select_related("step__series"), pk=request.POST.get("id") or 0)
        try:
            overlaps = editing.resize_part(part, minutes)
        except PlannerError as error:
            return _back_to(request, part.step.series_id, error)
        series_id = part.step.series_id
    else:
        series = get_object_or_404(Series, pk=request.POST.get("id") or 0)
        try:
            original = datetime.fromisoformat(request.POST.get("start", ""))
            if original.tzinfo is None:
                raise ValueError("naive")  # noqa: TRY301
            overlaps = editing.resize_occurrence(series, original, minutes)
        except ValueError:
            messages.warning(request, "No such occurrence.")
            return HttpResponseRedirect(here)
        except PlannerError as error:
            return _back_to(request, series.pk, error)
        series_id = series.pk
    if overlaps:
        messages.warning(request, f"It overrides {', '.join(overlaps)} there.")
    return _back_to(request, series_id)


@require_http_methods(["POST"])
@reports_moves
@undoable("rescheduled something")
def reschedule(request: HttpRequest) -> HttpResponse:
    """Set when one block starts and ends: `kind` is part or occurrence, `when_0` the date, `when_1` the start
    time and `end` the end time (an end that is not after the start means the next day)."""
    here = _next_url(request) or reverse("planner:agenda")
    form = MoveStepForm(request.POST)
    try:
        end_time = time.fromisoformat(request.POST.get("end", ""))
    except ValueError:
        end_time = None
    if not form.is_valid() or form.cleaned_data["when"] is None or end_time is None:
        messages.warning(request, "Pick a date, a start time and an end time.")
        return HttpResponseRedirect(here)
    start = form.cleaned_data["when"]
    end = datetime.combine(timezone.localtime(start).date(), end_time, tzinfo=timezone.get_current_timezone())
    if end <= start:
        end += timedelta(days=1)
    if request.POST.get("kind") == "part":
        part = get_object_or_404(StepPart.objects.select_related("step__series"), pk=request.POST.get("id") or 0)
        try:
            overlaps = editing.place_part(part, start, end)
        except PlannerError as error:
            return _back_to(request, part.step.series_id, error)
        series_id = part.step.series_id
    else:
        series = get_object_or_404(Series, pk=request.POST.get("id") or 0)
        try:
            original = datetime.fromisoformat(request.POST.get("start", ""))
            if original.tzinfo is None:
                raise ValueError("naive")  # noqa: TRY301
            overlaps = editing.place_occurrence(series, original, start, end)
        except ValueError:
            messages.warning(request, "No such occurrence.")
            return HttpResponseRedirect(here)
        except PlannerError as error:
            return _back_to(request, series.pk, error)
        series_id = series.pk
    if overlaps:
        messages.warning(request, f"It overrides {', '.join(overlaps)} there.")
    return _back_to(request, series_id)


@require_http_methods(["POST"])
@reports_moves
@undoable("put an occurrence back")
def occurrence_restore(request: HttpRequest, pk: int) -> HttpResponse:
    skip = get_object_or_404(Skip, pk=pk)
    editing.restore_occurrence(skip)
    return _back_to(request, skip.series_id)


@require_http_methods(["POST"])
@reports_moves
def undo(request: HttpRequest) -> HttpResponse:
    """Undo the latest change (`revision`, when it comes from a button, must still be the latest)."""
    here = _next_url(request) or reverse("planner:agenda")
    try:
        revision = int(request.POST.get("revision", "")) if request.POST.get("revision") else None
        label = history.undo(revision)
    except (ValueError, PlannerError) as error:
        messages.warning(request, str(error) if isinstance(error, PlannerError) else "That is not a change.")
    else:
        messages.info(request, f"Undid: {label}.")
    return HttpResponseRedirect(here)
