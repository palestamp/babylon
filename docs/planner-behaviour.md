# Planner behaviour

This document records the decisions from the [issue #471](https://github.com/palestamp/babylon/issues/471) review. **Change** describes intended behaviour that needs implementation. **Preserve** describes behaviour to keep during the copy review. Recommendations and open cases are separate below. See the [Planner copy specification](planner-copy.md) for the words shown on screen and the [Babylon UI writing guide](ui-writing-guide.md) for shared conventions.

## Energy and rest

### What the planner controls

| Activity | Counts towards energy | Requires rest | Maximum block duration applies |
| --- | --- | --- | --- |
| Draining project block scheduled by the planner | Yes | Yes | Yes |
| Draining event | Yes | Yes | No |
| Other project block scheduled by the planner | No | No | Yes |
| Other event | No | No | No |
| Availability hours | No | No | No |

**Change.** Draining events use the same daily budget as draining project work. This includes moved and repeating events and imported events marked Draining. Apply the same explanation of Draining to both forms.

**Preserve.** The planner schedules project work around events. It never moves, splits, shortens or skips an event to meet an energy, rest or block limit. Never flag an event for exceeding the maximum block duration. A person can still edit an event at its source. Existing overlap indicators concern calendar conflicts and remain independent of duration.

A long step can be split only if the step allows it. If an unsplittable step exceeds the maximum block duration, explain why it cannot be scheduled. Keep completed work and manually fixed blocks in place when recalculating the plan.

### Daily accounting

**Change.** Calculate the time covered by at least one draining activity. Count each minute once across all such activities, including overlapping events and fixed project blocks. Use actual scheduled or recorded times after moves, skips and edits. Exclude skipped occurrences, unscheduled work, rest itself and availability hours. A project and its individual blocks never count twice.

The scheduler, Week indicator and explanations must agree on usage. Reserve time for fixed commitments before placing flexible draining work. If fixed commitments exceed the budget, keep them, show the excess for the day and schedule no additional draining work that day. Non-draining work can still use available time.

| Example | Expected result |
| --- | --- |
| Draining events 09:00–11:00 and 10:00–12:00 | 3 h of energy used |
| Add a draining block 10:30–11:00 fixed by hand | Still 3 h used |
| 5 h budget, 3 h of draining events | Up to 2 h of additional draining work, subject to other constraints |
| 4 h budget, 5 h of fixed draining activities | 5 h used, 1 h over, fixed times unchanged |
| Skip or move a draining event | Recalculate affected days, counting the event only where it occurs |

### Limits and defaults

**Change.** In both Settings and Week, a budget of **0 minutes** means no energy is available for automatic scheduling. **Unlimited** removes the daily cap. Continue to show energy used and apply rest even when unlimited. A single day can override the default. **Restore default** makes that day follow the planner setting again.

| Setting | Meaning of the control |
| --- | --- |
| Maximum block duration | Positive minutes or **Unlimited**. Governs automatic project blocks only. |
| Daily energy budget | Minutes including zero, or **Unlimited**. Applies to draining events and project blocks. |
| Rest per hour | Minutes per hour. Zero means no required rest. |
| Maximum rest duration | The longest rest after a draining activity, in steps of 5 min, at least 5 min. |
| Avoid rescheduling within | Hours. Zero disables the preference for keeping upcoming work in place. |
| Keep history for | Positive days or **Keep indefinitely**. The Google Calendar exception still applies. |

A blank numerical setting uses its default. Treat the absence of an override, a literal zero and an unlimited value as distinct concepts. Show **Energy · 3 h / 5 h** for a finite budget. The numerator is scheduled or recorded time, including fixed draining events. For unlimited days show usage and **Unlimited**. For a zero budget, handle both zero usage and excess without dividing by zero.

### Rest calculation

**Change.** For each draining activity, calculate rest from its actual duration, round it **up** to a multiple of five minutes, then cap it at the maximum rest duration. Maximum block duration has no effect on rest. The maximum rest duration replaces the earlier limit on the activity minutes that count towards rest. Convert stored values and undo snapshots so that no plan changes.

```text
earned minutes = 5 × ceil(activity minutes × rest per hour / 60 / 5)
rest minutes = min(earned minutes, maximum rest duration)
```

**Preserve.** Allow non-draining activities during rest. When scheduling a draining block, allow for rest after earlier draining work and before the next draining commitment. Fixed events remain at their given times even when they leave too little rest.

**Acceptance example.** With a 60 min maximum block, 15 min of rest per hour and a 30 min maximum rest duration, the live example in Settings and the planner should give these results.

| Draining duration | Energy used in isolation | Rest |
| --- | --- | --- |
| 30 min | 30 min | 10 min |
| 60 min | 60 min | 15 min |
| 90 min | 90 min | 25 min |
| 120 min | 120 min | 30 min |
| 180 min | 180 min | 30 min |

A workshop from 09:00 to 12:00 stays intact. The earliest possible next draining block starts at 12:30. Three hours of splittable draining project work could instead run 09:00–10:00, 10:15–11:15 and 11:30–12:30, with rest until 12:45. Assume enough budget and availability. In the example table, durations above 60 min represent fixed activities. The collapsible example in Settings should update with the selected values.

## Dates and recurrence

**Change.** Apply the same local date convention to projects, steps, events and schedules. A date-only start means midnight at the beginning of that date. A date-only end includes the whole date. An explicit time, including 00:00, takes precedence. Leave an optional date blank to omit that bound.

- A project or step with a date-only deadline can finish up to the following midnight. A step with an earlier effective deadline still has to meet it.
- **Repeat until** limits the start of the final occurrence. For a date-only end on Friday, include Friday evenings and exclude Saturday 00:00. An explicit Friday 00:00 excludes Friday evenings. An occurrence starting within the range may end after it.
- Availability hours repeat on the selected weekdays from the start date through the end date. No weekdays means a single occurrence on the start date. An end clock time at or before the start clock time ends the following day.

Verify that reopening and saving a form preserves the boundary. Test local midnight, clock changes, an explicit midnight and recurring events moved individually. Keep the meaning of existing exact timestamps and the source calendar's recurrence rules. In particular, changing the interpretation of a new date-only input must not silently extend an existing event series.

## Project status and priorities

**Change.** Show an explicit status for every project in Plan. Use remaining work, including any unscheduled portion of a split step. Ordinary fixed events have no **On track** status.

| Project state | Status |
| --- | --- |
| No steps exist | No steps |
| At least one step exists and every step is complete | Completed |
| No remaining work has a scheduled time | Unscheduled |
| Some remaining work has a time and some does not | Partially scheduled |
| The planned finish exceeds the project deadline | The amount late, such as **2 days late** |
| A step will miss its deadline but the project can still meet its own | Step late |
| All remaining work is scheduled and no applicable deadline is missed | On track |

A project without deadlines can be **On track**. Give the last scheduled time of a partially scheduled project as **Scheduled through**. Only show a planned finish for the whole project when all remaining work has a place. Keep **On track** visually quiet.

**Preserve.** The earliest of the project deadline and its unfinished steps' deadlines determines urgency. Dependencies still apply. For equal deadlines higher rows take priority, then the older project within a row. Moving a project or event onto a row shares its priority. Dropping it between rows creates a level. Overlapping events keep their times. Where the planner marks an overlap, the lower-priority event receives the indicator. Count overlapping draining time once even when a manual move suppresses that indicator.

## Feedback before and after a change

The [copy specification](planner-copy.md) includes context-sensitive messages. Some require the interface to compare the draft with the saved plan. Test these cases separately from the wording itself.

| Action | Expected feedback |
| --- | --- |
| Change a step’s unit after logging 40 pages | Before saving, warn that the page counts will be removed and the time kept. Editing the title alone gives no such warning. |
| Log 65 pages in total after recording 40 of 100 | Preview 25 more pages and 35 remaining. For a time-based step with 60 min left, logging 25 min leaves 35 min. |
| Move the earliest start past a fixed block | Identify which fixed time will be released. Keep later fixed blocks and completed work intact. |
| Change a 45 min upcoming block to 60 min | Show a 15 min increase to the step estimate. Correcting a completed block on an open step affects the remaining work instead. |
| Change a schedule used by several projects | Report actual changes to the plan after saving. Only show affected projects, moved steps or new deadline problems when the planner can identify them. |

Keep warnings about permitted choices distinct from validation errors. Calculate specific amounts, conflicts and causes from the plan. If the cause is unknown, show the established status without guessing. The planner should never recommend changing a fixed event because of its duration.

## Other interactions to preserve

- **Availability.** Schedules restrict eligible hours and can overlap without reserving time. Project weekdays further restrict them. An empty hours-based schedule has no available time. Deleting a schedule frees its projects from that schedule and removes its exclusions from other schedules. Changing repeating hours, weekdays or start date replaces prior changes made to this and following hours.
- **Steps.** Enter cumulative quantities for progress in units and minutes worked in the current block for time-based progress. Changing the unit removes recorded quantities while preserving recorded time. Resume sets the earliest possible continuation. Only the latest eligible completed work can be reopened.
- **Fixed times.** Fixing one block leaves earlier work eligible for scheduling. Moving the earliest start of the remaining step releases earlier fixed times for that step. Changing only the deadline leaves fixed times intact. Resizing an upcoming block changes the step estimate. Correcting completed time on an open step adjusts the remaining work.
- **Week.** Avoid rescheduling within the configured interval when feasible. Missed work, conflicts and changed constraints can override this preference. An explicit fixed time has stronger protection. Taking a day off removes the day's working hours and work calendar restrictions while keeping invitations.
- **Settings.** Saving recalculates the plan. Restore defaults applies to scheduling, energy, history and appearance. Working hours and calendar connections are separate. Age-based cleanup keeps projects in progress. Imported events are kept for at most seven days after they end. The existing limit on the number of undo entries still applies.
- **Calendars.** Ignore all-day invitations. All-day busy periods from the work calendar reserve the day. Count a meeting present in both feeds once. Use the last successful work sync for up to an hour. If it is older or absent, treat working hours as busy and retain known meetings until sync succeeds.
- **Year.** Include scheduled or recorded project blocks and events marked **Show in year view**. Keep completed work visible while retained. Exclude unscheduled placeholders.

## Parallel implementation plan

Start from a revision that includes [PR #475](https://github.com/palestamp/babylon/pull/475). Its wording changes shipped in 0.56.2. The specifications here supersede the earlier choices of terminology.

| Workstream | Scope | Shared decision to settle first |
| --- | --- | --- |
| Scheduling | Energy accounting, rest, independent scheduling rules and solver tests | How to represent unlimited budgets, literal zero and daily usage |
| Settings and dates | Stored settings, day overrides, undo, recurrence boundaries and migrations | How to read older settings and timestamps without changing their meaning |
| Interface | Page copy, status display, Week controls, explanations and browser tests | Which values and reasons the scheduling and settings code will supply |

Coordinate edits to shared forms, views and test fixtures. Give each shared file one owner during integration. Verify the same scenarios in the solver and the interface before shipping wording that describes a new rule.

## Implementation and verification notes

These are engineering recommendations for the implementation phase. Paths below are relative to [webapp/planner](../webapp/planner/).

1. Update [the scheduling rules](../webapp/planner/how-it-works.md), then their independent checks in `rules/world.py` and `rules/golden.py`. The current checks exclude events from energy and hard-code rest amounts. Use configured values and verify the rules independently of solver output.
2. Keep old data meaningful. Existing global zero budgets mean unlimited, while existing zero day overrides mean no energy. Preserve those meanings in stored settings, environment defaults and both old and new undo snapshots. Check `models.py`, `services/config.py`, `services/history.py`, `services/editing/days.py` and `services/scheduler.py`. Audit truthiness checks that could turn a zero duration into unlimited.
3. Reconcile `solver/problem.py`, `solver/grid.py`, `solver/chains.py` and `services/weekview.py`. Test adding and removing overlapping work in either order, moving an event across days, partial completion, skipped occurrences, re-planning, sync and undo. A remaining overlapping event must still contribute its full time after its neighbour is removed.
4. Review `forms.py`, `solver/recurrence.py`, `services/windows.py` and the step editor's date handling. A deadline comparison and a recurrence start cutoff have different boundary semantics. Audit `mcp/forms.py` separately for clients that rely on date-only values meaning midnight. Check `services/overview.py` and `views.py` against all project status cases.
5. Check form and browser tests, scheduling rules, golden plans, calendar import and assistant-facing explanations. Review any changed expected schedules before updating fixtures. Verify the revised controls, errors and warnings on a 320 px viewport and by keyboard.

## Recommendations awaiting confirmation

- **Midnight.** The solver currently apportions project time to local days while Week attributes a block to its start day. Prefer splitting actual elapsed time at local midnights for both. A 23:30–00:30 activity would use 30 minutes on each day.
- **Rest after overlapping fixed events.** Counting overlapping energy once is settled. Preserve the existing approach of respecting the latest individual rest end unless the product should instead calculate one rest period for the combined span.
- **Multiple statuses.** When missing work and lateness coexist, lead with scheduling coverage and retain known lateness in the details. This avoids implying a reliable finish date where one is unavailable.
