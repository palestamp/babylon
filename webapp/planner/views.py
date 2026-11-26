from datetime import date, datetime, timedelta

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django_htmx.http import HttpResponseClientRedirect

from .forms import MoveStepForm, SeriesForm, SettingsForm, StepForm
from .models import Series, Skip, Step, StepPart
from .services import config, editing, priorities, scheduler
from .services.editing import PlannerError
from .services.scheduler import Occurrence
from .services.weekview import build_week, monday_of

AGENDA_DAYS = 14
UPCOMING_OCCURRENCES = 10


def _detail_url(series_id: int) -> str:
    return reverse("planner:series_detail", args=(series_id,))


def _back_to(request: HttpRequest, series_id: int, error: PlannerError | None = None) -> HttpResponse:
    if error is not None:
        messages.warning(request, str(error))
    return HttpResponseRedirect(_detail_url(series_id))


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
    return render(
        request,
        "planner/agenda.html",
        {
            "days": days.items(),
            "unplaceable": [{"step": s, "reason": result.placements[s.pk].reason} for s in result.unplaceable],
            "late": result.late,
            "overview": overview,
        },
    )


def week(request: HttpRequest) -> HttpResponse:
    now = timezone.now()
    _, result = scheduler.current_synced(now)
    try:
        wanted = date.fromisoformat(request.GET.get("start", ""))
    except ValueError:
        wanted = timezone.localdate(now)
    grid = build_week(result.occurrences, monday_of(wanted), now, timezone.get_current_timezone())
    return render(request, "planner/week.html", {"week": grid, "this_week": monday_of(timezone.localdate(now))})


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
    }
    if series.kind == Series.Kind.CHAIN:
        ordered = sorted((s for s in snapshot.steps if s.series_id == pk), key=lambda s: s.position)
        first_open = next((s for s in ordered if s.done_at is None), None)
        next_part = next(
            (
                p.pk
                for p in sorted(snapshot.parts, key=lambda p: p.index)
                if first_open and p.step_id == first_open.pk and p.done_at is None
            ),
            None,
        )  # the part that can be committed to
        context["rows"] = [
            {
                "step": step,
                "placement": result.placements[step.pk],
                "next_part": next_part if step == first_open else None,
            }
            for step in ordered
        ]
    else:
        mine = [o for o in result.occurrences if o.series.pk == pk and o.end >= now]
        context["occurrences"] = mine[:UPCOMING_OCCURRENCES]
        context["skips"] = [
            s for s in snapshot.skips if s.series_id == pk and s.moved_to is None and s.original_start >= now
        ]
    return render(request, "planner/series_detail.html", context)


@require_http_methods(["GET", "POST"])
def series_new(request: HttpRequest) -> HttpResponse:
    form = SeriesForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        return HttpResponseRedirect(_detail_url(editing.save_series(form).pk))
    return render(request, "planner/series_form.html", {"form": form, "series": None})


@require_http_methods(["GET", "POST"])
def series_edit(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = SeriesForm(request.POST or None, instance=series)
    if request.method == "POST" and form.is_valid():
        return HttpResponseRedirect(_detail_url(editing.save_series(form).pk))
    return render(request, "planner/series_form.html", {"form": form, "series": series})


@require_http_methods(["POST"])
def series_delete(request: HttpRequest, pk: int) -> HttpResponse:
    editing.delete_series(get_object_or_404(Series, pk=pk))
    return HttpResponseClientRedirect(reverse("planner:agenda"))


@require_http_methods(["POST"])
def step_add(request: HttpRequest, pk: int) -> HttpResponse:
    series = get_object_or_404(Series, pk=pk)
    form = StepForm(request.POST)
    try:
        if form.is_valid():
            editing.add_step(series, form)
        else:
            messages.warning(request, "A step needs a title and a duration.")
    except PlannerError as error:
        return _back_to(request, pk, error)
    return _back_to(request, pk)


@require_http_methods(["GET", "POST"])
def step_edit(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step.objects.select_related("series"), pk=pk)
    form = StepForm(request.POST or None, instance=step)
    if request.method == "POST" and form.is_valid():
        editing.save_step(form)
        return _back_to(request, step.series_id)
    return render(request, "planner/step_form.html", {"form": form, "step": step})


@require_http_methods(["POST"])
def step_delete(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step, pk=pk)
    editing.delete_step(step)
    return HttpResponseClientRedirect(_detail_url(step.series_id))


@require_http_methods(["POST"])
def step_done(request: HttpRequest, pk: int) -> HttpResponse:
    step = get_object_or_404(Step.objects.select_related("series"), pk=pk)
    try:
        editing.set_done(step, done=request.POST.get("done") == "1")
    except PlannerError as error:
        return _back_to(request, step.series_id, error)
    return _back_to(request, step.series_id)


@require_http_methods(["POST"])
def part_done(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(StepPart.objects.select_related("step__series"), pk=pk)
    try:
        editing.set_part_done(part, done=request.POST.get("done") == "1")
    except PlannerError as error:
        return _back_to(request, part.step.series_id, error)
    return _back_to(request, part.step.series_id)


@require_http_methods(["POST"])
def part_commit(request: HttpRequest, pk: int) -> HttpResponse:
    part = get_object_or_404(StepPart.objects.select_related("step__series"), pk=pk)
    try:
        editing.set_part_committed(part, committed=request.POST.get("commit") == "1")
    except PlannerError as error:
        return _back_to(request, part.step.series_id, error)
    return _back_to(request, part.step.series_id)


@require_http_methods(["GET", "POST"])
def priorities_page(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        series = get_object_or_404(Series, pk=request.POST.get("series") or 0)
        try:
            if request.POST.get("join", "") != "":
                priorities.place(series, join=int(request.POST["join"]))
            else:
                priorities.place(series, gap=int(request.POST["gap"]))
        except ValueError, KeyError:
            messages.warning(request, "That is not a place on the list.")
        return HttpResponseRedirect(reverse("planner:priorities"))
    rows = priorities.levels()
    shown = [{"index": i, "level": len(rows) - i, "series": row} for i, row in enumerate(rows)]
    return render(request, "planner/priorities.html", {"rows": shown, "last": len(rows) - 1, "end": len(rows)})


@require_http_methods(["GET", "POST"])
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
    return render(request, "planner/settings.html", {"rows": rows, "form": form})


@require_http_methods(["POST"])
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
        messages.warning(request, f"It overlaps {', '.join(overlaps)}, which has higher priority.")
    return _back_to(request, part.step.series_id)


@require_http_methods(["POST"])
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
            messages.warning(request, f"It overlaps {', '.join(overlaps)}, which has higher priority.")
    return _back_to(request, pk)


@require_http_methods(["POST"])
def occurrence_restore(request: HttpRequest, pk: int) -> HttpResponse:
    skip = get_object_or_404(Skip, pk=pk)
    editing.restore_occurrence(skip)
    return _back_to(request, skip.series_id)
