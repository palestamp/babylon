"""What the week's dialog and a project's page both show of a step, and what they offer to do with it: how far it is, its
window, where its work is planned, and the next thing you can finish. Both pages carry it as data, for the same templates
(`partials/step_*.html`, `static/planner/js/step-panel.js`), so they can't say different things about one step."""

from collections import defaultdict
from datetime import datetime, timedelta

from django.urls import reverse
from django.utils import timezone

from .models import Series, Step, StepPart
from .services import scheduler
from .services.amounts import Left, minutes_left, work_left
from .services.editing.common import MIN_LENGTH
from .services.windows import (
    Limit,
    at_said,
    date_said,
    deadline_said,
    effective_deadline,
    inherited_deadlines,
    last_day,
    own_start,
    span_said,
    start_said,
    starts_on,
    timed,
)
from .solver import PartPlan, Placement, in_minutes

Data = dict[str, object]
NO_TIME = "No time is available for this step."


def present(data: Data) -> Data:
    """Without what there isn't: the templates show a thing only when it is there."""
    return {name: value for name, value in data.items() if value not in (None, False, "", [])}


def url(name: str, pk: int) -> str:
    return reverse(f"planner:{name}", args=(pk,))


def local_iso(moment: datetime) -> str:
    """By the clock on the wall, for the page to compare with what its date and time fields hold: "2027-01-02T10:00"."""
    return f"{timezone.localtime(moment):%Y-%m-%dT%H:%M}"


def _hm(minutes: int) -> str:
    return scheduler.hm(timedelta(minutes=minutes))


def misses(placement: Placement, deadline: datetime) -> bool:
    """The step ends after its effective deadline, or is late for want of room."""
    return placement.late or (placement.end is not None and placement.end > deadline)


class Panels:
    """The steps of a plan, as a page shows them. Reads only the rows the plan was made from."""

    def __init__(self, snapshot: scheduler.Snapshot, plan: scheduler.Plan, now: datetime) -> None:
        self.plan, self.now = plan, now
        self.parts: defaultdict[int, list[StepPart]] = defaultdict(list)
        for part in sorted(snapshot.parts, key=lambda part: part.index):
            self.parts[part.step_id].append(part)
        self.steps: defaultdict[int, list[Step]] = defaultdict(list)
        for step in sorted(snapshot.steps, key=lambda step: step.position):
            self.steps[step.series_id].append(step)
        self.series = {series.pk: series for series in snapshot.series}
        self.next_parts = scheduler.next_part_pks(snapshot)
        self._inherited: dict[int, dict[int, Limit]] = {}

    # --- what a step has

    def inherited(self, step: Step) -> Limit | None:
        """The deadline that others put on the step."""
        series = self.series[step.series_id]
        if series.pk not in self._inherited:
            self._inherited[series.pk] = inherited_deadlines(series, self.steps[series.pk])
        return self._inherited[series.pk].get(step.pk)

    def deadline(self, step: Step) -> Limit | None:
        return effective_deadline(step, self.inherited(step))

    def first_open(self, series: Series) -> Step | None:
        return next((step for step in self.steps[series.pk] if step.done_at is None), None)

    def open_parts(self, step: Step) -> list[StepPart]:
        return [part for part in self.parts[step.pk] if part.done_at is None]

    def worked_on(self, step: Step) -> bool:
        return any(part.done_at is not None for part in self.parts[step.pk])

    def amount_left(self, step: Step) -> Left | None:
        return work_left(step, self.parts[step.pk]) if step.done_at is None else None

    def minutes_left(self, step: Step) -> int:
        return minutes_left(step, self.parts[step.pk]) if step.done_at is None else 0

    # --- what a page shows of it

    def about(self, step: Step) -> Data:
        """What is the same wherever the step is shown."""
        return present(
            {
                "pk": step.pk,
                "position": step.position,
                "title": step.title,
                "description": step.description,
                "edit_url": url("step_about", step.pk),
                "url": f"{url('series_detail', step.series_id)}#step-{step.pk}",  # opens it there
                "progress": self._progress(step),
                "window": self._window(step) if step.done_at is None else None,
            }
        )

    def _progress(self, step: Step) -> Data:
        """ "3 of 7 questions completed", "1 h 30 min remaining"."""
        left = self.amount_left(step)
        done = ""
        if step.amount is not None:
            done = f"{step.amount - (left.amount if left is not None else 0)} of {step.amount} {step.unit} completed"
        elif step.done_at is not None:
            done = "Completed"
        return present(
            {"done": done, "left": f"{_hm(self.minutes_left(step))} remaining" if step.done_at is None else ""}
        )

    def _window(self, step: Step) -> Data:
        """The step's own limits, for their editor, what its project or a later step asks for, and the two that hold: the
        start it `begins` from and when it is `due`, each with who set it if that isn't the step."""
        series = self.series[step.series_id]
        start, inherited, due = own_start(step, self.now), self.inherited(step), self.deadline(step)
        starts_later = series.not_before is not None and (start is None or series.not_before > start)
        placement = self.plan.placements[step.pk]
        pinned = [part for part in self.open_parts(step) if part.pinned]
        begins = start
        if starts_later and series.not_before is not None and series.not_before > self.now:
            begins = series.not_before
        whose = ["from the project" if begins != start else "", f"from {due.source}" if due and due.source else ""]
        if whose[0] == whose[1]:
            whose[0] = ""  # both are the project's: said once, after the two
        data: Data = {
            "begins": begins and present({"said": date_said(begins), "source": whose[0]}),
            "due": due and present({"said": date_said(due.moment, ends=True), "source": whose[1]}),
            "start": start
            and {
                "at": local_iso(start),
                "date": f"{timezone.localdate(start)}",
                "time": f"{timezone.localtime(start):%H:%M}" if timed(start) else "",
                "said": start_said(start),
            },
            "deadline": step.deadline
            and {
                "at": local_iso(step.deadline),
                "date": f"{last_day(step.deadline)}",
                "time": f"{timezone.localtime(step.deadline):%H:%M}" if timed(step.deadline) else "",
                "said": deadline_said(step.deadline),
            },
            "project_start": series.not_before
            and starts_later
            and {"at": local_iso(series.not_before), "said": f"This project starts on {starts_on(series.not_before)}."},
            "inherited": inherited
            and {
                "at": local_iso(inherited.moment),
                "said": inherited.said,
                "whose": inherited.whose,
                "tighter": due == inherited,
            },
            "now": local_iso(self.now),
            "left": self.minutes_left(step),
            "finish": local_iso(placement.end) if placement.end is not None else "",
            "pins": [{"at": local_iso(part.start), "said": at_said(part.start)} for part in pinned],
            "trouble": self.trouble(step),
        }
        return present(data)

    def trouble(self, step: Step) -> str:
        """What is wrong with where the step is planned, if anything."""
        placement, due = self.plan.placements[step.pk], self.deadline(step)
        start = own_start(step, self.now)
        if start is not None and due is not None and start >= due.moment:
            return f"The earliest start is after {due.whose}."
        if placement.unplaceable or any(part.no_room for part in placement.parts):
            return placement.reason or NO_TIME
        if due is not None and placement.end is not None and placement.end > due.moment:
            return f"The planned finish is after {due.whose}."
        return ""

    # --- what you can do

    def blocked(self, step: Step, part: StepPart) -> str:
        """What has to be finished before a part that isn't the next one."""
        first = self.first_open(self.series[step.series_id])
        if first is not None and first != step:
            return f"Complete “{first.title}” first."
        before = [p for p in self.open_parts(step) if p.index < part.index]
        if not before:
            return ""
        return f"Complete block {self.parts[step.pk].index(before[0]) + 1} first."

    def finish(self, step: Step) -> Data | None:
        """Finishing the next work of the chain, all of it or only some; None when that isn't in this step."""
        if step.done_at is not None or self.first_open(self.series[step.series_id]) != step:
            return None
        pk = self.next_parts.get(step.series_id)
        remaining = self.open_parts(step)
        if pk is None or not remaining:  # it has no place in the plan, but may be finished all the same
            return {"url": url("step_done", step.pk), "label": "Complete step"}
        label = "Complete block" if len(remaining) > 1 else "Complete step"
        return present({"url": url("part_done", pk), "label": label, "log": self._log(step, remaining[0])})

    def _log(self, step: Step, part: StepPart) -> Data | None:
        """Recording only some of the next part: as where you are now in the step's own unit, or in minutes."""
        left, minutes = self.amount_left(step), in_minutes(part.length)
        data: Data = {"url": url("part_partly_done", part.pk), "left": self.minutes_left(step)}
        if left is not None:
            if left.amount < 2 or left.minutes < 2 * MIN_LENGTH:
                return None
            before = (step.amount or 0) - left.amount
            return data | {"unit": left.unit, "total": step.amount, "before": before}
        if minutes < 2 * MIN_LENGTH:
            return None
        return data | {"minutes": minutes, "start": timezone.localtime(part.start).isoformat()}

    def planned(self, step: Step, part: PartPlan | scheduler.Occurrence, pk: int | None, editable: bool) -> Data:
        """When a part is planned, or was worked on, and putting it at an exact time."""
        pinned = part.pinned and not part.done
        label = "Recorded time" if part.done else "Fixed time" if pinned else "Planned time"
        data: Data = {
            "label": label,
            "said": "Unscheduled" if part.no_room else span_said(part.start, part.end),
            "no_room": part.no_room,
        }
        if editable and pk is not None:
            data["fix"] = {
                "url": url("part_fix", pk),
                "preview": url("part_preview", pk) if not part.done else "",
                "offer": "Correct time" if part.done else "Change time" if pinned else "Set fixed time",
                "date": f"{timezone.localdate(part.start)}",
                "time": f"{timezone.localtime(part.start):%H:%M}",
                "minutes": in_minutes(part.end - part.start),
                "estimate": step.duration_minutes,
                "done": part.done,
                "open": step.done_at is None,
            }
            if pinned:
                data["unpin"] = url("part_unpin", pk)
        return present(data)

    # --- only on the project's page

    def upcoming(self, step: Step) -> list[Data]:
        """The parts still to do, with a link that opens each in its week, and finishing the next one of several (of an
        only one it is finishing the step: `finish`)."""
        parts, due = self.plan.placements[step.pk].parts, self.deadline(step)
        first = self.first_open(self.series[step.series_id]) == step and len(self.open_parts(step)) > 1
        next_pk = self.next_parts.get(step.series_id) if first else None
        found = []
        for number, part in enumerate(parts, start=1):
            if part.done:
                continue
            week = f"{reverse('planner:week')}?start={timezone.localdate(part.start)}#part-{part.pk}"
            found.append(
                self.planned(step, part, part.pk, editable=False)
                | present(
                    {
                        "part": number if len(parts) > 1 else None,
                        "parts": len(parts) if len(parts) > 1 else None,
                        "late": len(parts) > 1 and due is not None and not part.no_room and part.end > due.moment,
                        "week": week if part.pk is not None else "",
                        "complete": url("part_done", part.pk) if part.pk is not None and part.pk == next_pk else "",
                    }
                )
            )
        return found

    def completed(self, step: Step, reopens: bool) -> list[Data]:
        """What was recorded of the step; the latest of it can be taken back (`reopens`: no later work was done)."""
        done = [part for part in self.parts[step.pk] if part.done_at is not None]
        several = len(self.parts[step.pk]) > 1
        found: list[Data] = []
        for number, part in enumerate(done, start=1):
            said = [span_said(part.start, part.end)]
            if several:
                said.append(f"Block {number}")
            said.append(f"{part.amount} {step.unit}" if part.amount is not None else scheduler.hm(part.length))
            found.append({"said": " · ".join(said)})
        if reopens and found:
            whole = step.done_at is not None
            found[-1]["reopen"] = {
                "url": url("step_done", step.pk) if whole else url("part_done", done[-1].pk),
                "label": f"Reopen block {len(done)}" if several else "Reopen step",
            }
        return found
