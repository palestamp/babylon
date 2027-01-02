# Planner behaviour

What the planner's pages do. How work is planned, with the rules for energy, rest, priorities and overlaps, is only in [Golden rules](golden-rules.md), which the tests check word for word. The words on screen are in the [Planner copy specification](planner-copy.md), and shared conventions in the [Babylon UI writing guide](ui-writing-guide.md).

## Settings and limits

| Setting | Meaning of the control |
| --- | --- |
| Maximum block duration | Positive minutes or **Unlimited**. Governs automatic project blocks only. |
| Daily energy budget | Minutes including zero, or **Unlimited**. Applies to draining events and project blocks. |
| Rest per hour | Minutes per hour. Zero means no required rest. |
| Maximum rest duration | The longest rest after a draining activity, in steps of 5 min, at least 5 min. |
| Avoid rescheduling within | Hours. Zero disables the preference for keeping upcoming work in place. |
| Keep history for | Positive days or **Keep indefinitely**. The Google Calendar exception still applies. |

- A blank number uses its default. No override, a literal zero and an unlimited value are three different things.
- A budget of **0 minutes** leaves no energy for automatic scheduling. **Unlimited** removes the daily cap, and energy used is still shown.
- A single day can have its own budget, set in Week. **Restore default** makes that day follow the setting again.
- Saving recalculates the plan. Restore defaults applies to scheduling, energy, history and appearance. Working hours and calendar connections are separate.
- The example of energy and rest follows the three settings above it while they are being edited.

## Energy in Week

Show energy used against the budget, such as **Energy · 3 h / 5 h**. It includes fixed draining events and work already recorded. For an unlimited day show usage and **Unlimited**. If fixed commitments exceed the budget, show the excess. The planner, Week and the explanations must agree on usage.

Explain **Draining** in the same way for projects and events. Never flag an event for exceeding the maximum block duration, and never recommend changing a fixed event because of its duration. If a step can't be split and is longer than the maximum block duration, explain why it can't be scheduled.

## Dates and recurrence

The same convention applies to projects, steps, events and schedules. A date-only start means midnight at the beginning of that date. A date-only end includes the whole date. An explicit time, including 00:00, takes precedence. A blank optional date sets no bound. Reopening and saving a form preserves the boundary.

- A project or step with a date-only deadline can finish up to the following midnight. A step with an earlier effective deadline still has to meet it.
- **Repeat until** limits the start of the final occurrence. A date-only end on Friday includes Friday evening and excludes Saturday 00:00. An explicit Friday 00:00 excludes Friday evening. An occurrence starting within the range may end after it.
- Availability hours repeat on the selected weekdays from the start date through the end date. No weekdays means a single occurrence on the start date. An end clock time at or before the start clock time ends the following day.

## Project status

Every project in Plan has a status, based on its remaining work, including any unscheduled portion of a split step. Ordinary fixed events have no **On track** status.

| Project state | Status |
| --- | --- |
| No steps exist | No steps |
| At least one step exists and every step is complete | Completed |
| No remaining work has a scheduled time | Unscheduled |
| Some remaining work has a time and some does not | Partially scheduled |
| The planned finish exceeds the project deadline | The amount late, such as **2 days late** |
| A step will miss its deadline but the project can still meet its own | Step late |
| All remaining work is scheduled and no applicable deadline is missed | On track |

- When work is both unscheduled and late, the status leads with what is unscheduled, and the details keep the known lateness. This avoids implying a reliable finish date where there is none.
- A project without deadlines can be **On track**. Keep that status visually quiet.
- Give the last scheduled time of a partially scheduled project as **Scheduled through**. Only show a planned finish for the whole project when all remaining work has a place.

## Feedback before and after a change

| Action | Expected feedback |
| --- | --- |
| Change a step’s unit after logging 40 pages | Before saving, warn that the page counts will be removed and the time kept. Editing the title alone gives no such warning. |
| Log 65 pages in total after recording 40 of 100 | Preview 25 more pages and 35 remaining. For a time-based step with 60 min left, logging 25 min leaves 35 min. |
| Move the earliest start past a fixed block | Identify which fixed time will be released. Keep later fixed blocks and completed work intact. |
| Change a 45 min upcoming block to 60 min | Show a 15 min increase to the step estimate. Correcting a completed block on an open step affects the remaining work instead. |
| Change a schedule used by several projects | Report actual changes to the plan after saving. Only show affected projects, moved steps or new deadline problems when the planner can identify them. |

Keep warnings about permitted choices distinct from validation errors. Calculate specific amounts, conflicts and causes from the plan. If the cause is unknown, show the established status without guessing.

## Other interactions

- **Events with several times.** A repeating event can have any number of times, each with its own start, duration, repeat and end, such as Tuesday and Thursday at 20:00 and Saturday at 17:00. They share everything else: title, colour, priority, draining. Two times of one event never overlap. Moving, skipping or changing “this and following” or “all” events only concerns the time the event belongs to. Changing the start, duration or repeat of a time replaces its earlier changes to this and following events and keeps the dates skipped or moved one by one. When the first time is deleted, the next one takes its place. A single event has one time, and the times of a synced event are Google's.
- **Editing when an event is.** Every time of an event is edited in **Edit event**, and nowhere else. Each is a line that opens, as the steps of a project are: inside are its start, duration and repeat, and what was changed of it (its changed times and skipped dates). Lines open and close freely and keep what was typed. One **Save changes** saves the event and all its times together, or nothing when something is wrong: then the time with the error is open. Adding or deleting a time, restoring a skipped date and removing a changed time also wait for it. A line with unsaved changes says so, also while it is closed, and leaving the page with any asks first. An event always keeps at least one time. A one-off event has a single line and no other times. A new event gets its first time in its own form. The event's page names its times, each a link to where it is edited, and lists the dates to come. In the week, a block links to its own time.
- **Availability.** Schedules can overlap without reserving time. Project weekdays further restrict them. An empty hours-based schedule has no available time. Deleting a schedule frees its projects from it and removes its exclusions from other schedules. Changing repeating hours, weekdays or start date replaces prior changes made to this and following hours.
- **Priorities.** Moving a project or event onto a row shares its priority. Dropping it between rows creates a level.
- **Steps.** Enter cumulative quantities for progress in units and minutes worked in the current block for time-based progress. Changing the unit removes recorded quantities while preserving recorded time. Resume sets the earliest possible continuation. Only the latest eligible completed work can be reopened.
- **Fixed times.** Fixing one block leaves earlier work eligible for scheduling. Moving the earliest start of the remaining step releases earlier fixed times for that step. Changing only the deadline leaves fixed times intact. Resizing an upcoming block changes the step estimate. Dragging its bottom edge changes when it ends; dragging its top edge changes when it starts, which also fixes its time. Correcting completed time on an open step adjusts the remaining work.
- **Week on a phone.** The planner opens on Today: what is on or still to come, and fixed work that isn't completed. It can be installed on the Home Screen and has no offline support.
- **Dragging in Week.** A mouse drags at once, a finger after holding a block still. Held beside the days or over previous / next, the page turns. The rest after a draining block goes with it and is not shown at its old time; the rest after other blocks stands out meanwhile. Escape puts the block back, and a drop at the old time saves nothing. A block dropped outside its step's dates, or later while the step has other unfinished blocks, asks whether to fix this block or to start the remaining work there.
- **Adding in Week.** Add, or a click on empty time, opens a short form for an event, a project or a step. A range can be drawn with a mouse. New project work is never fixed at that time.
- **Opening a block.** The dialog stays short. An unsaved draft is never thrown away by something else. Blocks are moved and released only in Week; a project's page reads, edits and completes its steps.
- **Before 06:00.** The grid runs from 06:00 to midnight. What ends by 06:00 is named in the head of its day.
- **Week.** The planner avoids rescheduling within the configured interval when feasible. Missed work, conflicts and changed constraints can override this preference. An explicit fixed time has stronger protection. Taking a day off removes the day's working hours and work calendar restrictions while keeping invitations.
- **History.** Age-based cleanup keeps projects in progress. Imported events are kept for at most seven days after they end. The number of undo entries is also limited.
- **Calendars.** Ignore all-day invitations. All-day busy periods from the work calendar reserve the day. Count a meeting present in both feeds once. Use the last successful work sync for up to an hour. If it is older or absent, treat working hours as busy and retain known meetings until sync succeeds.
- **Year.** Include scheduled or recorded project blocks and events marked **Show in year view**. Keep completed work visible while retained. Exclude unscheduled placeholders.
