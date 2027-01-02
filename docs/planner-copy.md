# Planner copy specification

Target English copy for [issue #471](https://github.com/palestamp/babylon/issues/471). Use the [Babylon UI writing guide](ui-writing-guide.md) for shared conventions, [Planner behaviour](planner-behaviour.md) for what the pages do and [Golden rules](golden-rules.md) for how work is planned.

**Reading the examples.** Bold text names a control, heading or status. Table entries and quoted lines give interface copy. Names, dates, quantities and times illustrate real values to insert at runtime. Use the correct singular or plural and omit clauses that don't apply.

**Behaviour** identifies copy that depends on a change to the Planner. Release it with the corresponding behaviour. **Proposal** marks an additional design suggestion. The remaining text is the copy target for the described state. Use it consistently in forms, Week, tooltips, accessible names, validation, confirmations and change summaries.

## Navigation

- Main tabs — **week**, **year**, **plan**, **settings**, in lowercase as in the other apps.
- Plan tabs — **Overview**, **Availability**, **Priorities**.
- Week — **Today**, **Week**, **Add**. Use **previous**, **this week**, **next** for navigation, also in lowercase. In Year, use **this year**.
- Use **Open project**, **Open step**, **Open event** and **Open schedule** for link titles when the destination needs clarification. Use **Close** for dismiss controls.

## Plan · Overview

Keep the overview free of introductory text. Show the **Draining** legend where the corresponding visual marker appears.

| Section | Columns | Action | Empty state |
| --- | --- | --- | --- |
| Projects | Project · Availability · Completed · Next block · Depends on · Status | New project | No projects yet. |
| Events | Event · Repeat · Next occurrence · Status | New event | No upcoming events. |

- A completed step count reads **3 of 12**. Use **No steps** if there are none. Use **Any time** for unrestricted availability and a dash for an absent date or dependency.
- Use **Synced events (12)** for the expandable list. Show “5 past events are available in Week.” only when applicable. Link **Week**. Keep retention details in Settings.
- **Proposal.** Leave the status of an ordinary event empty. Show **Overlap** where an overlap is reported.

### Project status

**Behaviour.** Show an explicit status for projects. Keep **On track** muted. Emphasise conditions requiring attention. Only show **On track** when all remaining work is scheduled and there are no missed deadlines.

| Display | When to use it |
| --- | --- |
| No steps | The project has no steps. |
| Completed | All steps are completed. |
| On track | All remaining work is scheduled on time, including projects with no deadlines. |
| 2 days late | The planned finish exceeds the project deadline. Use the actual gap, such as **45 min late**. |
| Step late | A step misses its deadline but the project can still finish on time. |
| Partially scheduled | Only some remaining work is scheduled. |
| Unscheduled | No remaining work is scheduled. |

Retain specific reasons in the details, such as “There isn't enough time before the fixed block at 14:00.” Keep a step missing its deadline distinct from a project finishing late.

## Plan · Priorities

**Projects**

> The earliest deadline among a project and its remaining steps determines its priority. When deadlines are equal, higher rows take precedence. Within a row, older projects come first.

**Events**

> When events overlap, the lower-priority event is marked. Both remain scheduled.

Label the extremes **Highest priority** and **Lowest priority**. Show **New row here** at a drop target. Place the instructions beside the rows.

> Drag an item onto a row to share its priority, or between rows to create a new priority level.
>
> On touchscreens, press and hold before dragging. With a keyboard, use Alt + ↑ or ↓.

Empty state — “No projects or events yet.” Omit the drag instructions when there are no rows.

## Plan · Availability

> Schedules define when projects can be planned. They can overlap and don't reserve time.
>
> Projects without a schedule can use any available time.

Use **New schedule**. Columns are **Schedule**, **Hours**, **Projects**. Examples include **Mon–Fri, 09:00–18:00**, **Any time except Work** and **No hours yet**. Offer **Add hours** and **Edit schedule**.

Empty state — “No schedules yet. Create one to restrict projects to specific hours.”

### New schedule and Edit Evenings

| Control | Copy or condition |
| --- | --- |
| Name · Colour | No hint. |
| Available at all times | You can exclude hours covered by other schedules. |
| Exclude schedules | Projects can be scheduled at any time outside the selected hours. |
| No eligible exclusions | No other schedules with hours yet. |
| Days · From · Until | If the end time is the same as or earlier than the start, the hours end the next day. |
| Creating without hours | Leave both times blank to add hours later. |
| Editing an empty schedule | Projects using this schedule can't be planned until you add hours. |

Show exclusions when **Available at all times** is selected. Otherwise show weekly hours on creation and the **Hours** list with **Add hours** on edit. Beside the form, a small week shows when projects can be scheduled, as the form stands. Its title is **This week**, **Week of 11 January** when the hours only begin later, or **Every week** for the hours typed for a new schedule. Actions are **Create schedule**, **Save changes** and **Delete schedule**.

### Add hours to Evenings and Edit hours for Evenings

| Field | Hint |
| --- | --- |
| Repeat on | Leave all days unchecked to apply these hours once. |
| From · Until | Use the same overnight hint as on the schedule form. |
| Start date | Repeating hours begin on the first selected weekday on or after this date. |
| End date | Leave blank to repeat indefinitely. |

Use **Add hours**, **Save changes** and **Delete hours**. For one-off hours use the start date. **Proposal.** Hide the end date and repeating hints when no days are checked.

Show **Changes to repeating hours** and **Skipped dates** only when populated. Use **Remove change** and **Restore**. When previous changes to this and following hours will be replaced, warn before saving.

> Changing the days, hours or start date replaces previous changes to the repeating schedule.

### Schedule messages

| Situation | Copy |
| --- | --- |
| Duplicate name | A schedule named “Evenings” already exists. |
| Reserved name | “default” is reserved. Choose another name. |
| Incomplete time range | Enter both a start and an end time. |
| Weekly hours without days on creation | Select at least one day. |
| Reversed dates | The end date can't be before the start date. |
| Switching to all times | Remove the existing hours before selecting “Available at all times”. |
| Excluded by another schedule | “Free time” excludes these hours. Remove that exclusion first. |
| Delete one set of hours | Delete these hours from “Evenings”? |
| Delete a schedule | Delete “Evenings”? All its hours will be deleted. The 3 projects using this schedule will switch to “Any time”. “Free time” will no longer exclude these hours. |

## Projects and events

Use **New project**, **Edit project**, **New event** and **Edit event**. Include the item's name when editing. Shared fields are **Title**, **Colour**, **Draining** and **Description**. Actions are **Create project**, **Create event**, **Save changes**, **Cancel** and the relevant delete action.

**Behaviour.** Give the same **Draining** hint to projects and events, including imported events.

> Counts towards your daily energy budget and requires rest before the next draining activity.

### Project form

| Field | Hint or option |
| --- | --- |
| Availability · Any time | The planner can use any free time. |
| Availability · schedule selected | The planner can only schedule this project's steps during these hours. |
| Link below Availability | View schedules ↗ |
| Earliest start | Leave the time blank to start from midnight. |
| Deadline | Leave the time blank to include the whole day. |
| Spread evenly | Distribute work across the available time until the deadline. Requires a deadline. |
| Depends on | Work on this project begins after the selected projects are complete. |
| No eligible dependencies | No other projects yet. |
| Available days | Only these days will be used, even if your schedule allows others. |

Group the final three controls under **More options**. Reuse the date hints for steps. When a project has no deadline, its steps can still have deadlines. Explain deadline precedence in **Priorities**.

### Event form and event details

- **Start**, **Duration (min)**, **Show in year view**. Omit the redundant explanation of the checkbox. A date without a start time means midnight.
- **Repeat** — **Never**, **Daily**, **Weekly**, **Weekdays**, **Every two weeks**, **Monthly**, **Custom**. Show only applicable choices.
- **Repeat until** — “Leave blank to repeat indefinitely.” **Behaviour.** A date without a time includes that entire day. When needed, add “The last event can start on this date.”
- **Custom** opens fields that read as a sentence: **Every** 2 **weeks**, **On** Mon, Thu; for months **On** “the same date” or “the first”, “the second”, “the third”, “the fourth”, “the last” and a weekday. Never ask for a rule in code. Hints, only when they apply: “Leave all days unchecked to repeat on the weekday of the start date.”, “The first event is on the first selected day after the start date.”, “Months without a 31st are skipped.”
- **Current rule** — offered only for a rule these fields can't show, which stays until another option is chosen: “These fields can't show this event's rule: FREQ=DAILY;COUNT=3. Choose another option to replace it.”
- Name the repeat on the event page and in Plan as the form does: “Weekdays”, “Mon, Wed, Fri, Sun”, “Every two weeks on Tue, Thu”, “Monthly on the first Monday”. **Custom** is only for a rule that the form can't show.
- **Times** — in **Edit event**, under the form of the event, each time of a repeating event on a line: “Tue, Thu, 20:00–22:00”, “Monthly on the first Monday, 19:00–20:00, until 5 Jan 2027”. For a one-off event the heading is **Time**, with a single line: “Fri 8 Jan 2027, 20:00–22:00”. At the end of a line, only when there are any: “1 changed time”, “2 skipped dates”, or **Moved** for a one-off event. The line opens the fields **Start**, **Duration (min)**, **Repeat** and **Repeat until**, then **Changed times** and **Skipped dates** of that time, each date with the checkbox **Remove change** or **Restore**, and, when there are several times, the checkbox **Delete this time** — “This includes past and future dates.” **Add time** adds an open line called **New time**, with **Remove**. A line with edits that aren't saved says **Unsaved changes**, and one to be deleted **Will be deleted**. The page has one **Save changes**, for the event and its times. The event's page names its times in the same words, each a link with the tooltip “Edit time”, and lists the dates of all of them under **Upcoming dates**. In Plan the repeats are joined: “Tue, Thu; Sat”.
- **New event** has a **Schedule** section. **Edit event** has **Times** instead.
- **Synced from Google Calendar** — “Change the title, time or repetition in Google Calendar. Changes you make here only affect the planner.” Offer **Open in Google Calendar** when available. Keep **Draining**, **Colour** and **Show in year view** editable locally.
- For an empty list of occurrences use “No upcoming dates.” For exceptions use **Changed times**, **Skipped dates** or **Cancelled in Google Calendar**. Offer **Remove change** or **Restore** only for editable entries. Use the [Week actions](#events-and-schedule-hours) for moves and skips.

### Validation and deletion

| Situation | Copy |
| --- | --- |
| Time without date | Enter a date as well. |
| Invalid deadline | The deadline must be after the earliest start. |
| Spread without deadline | Set a deadline to spread work evenly. |
| No available days | Select at least one day. |
| Circular dependency | These projects would depend on each other. Remove one of the dependencies. |
| Missing duration | Enter the event duration. |
| Missing rule | Enter a recurrence rule or select another repeat option. |
| Delete project | Delete “Learn Dutch”? All its steps and recorded progress will be deleted. Projects that depend on it will no longer have to wait. |
| Delete one-off event | Delete “Dentist”? |
| Delete repeating event | Delete all “Dutch lesson” events? This includes past and future dates. |
| Delete every time of an event | An event needs at least one time. To remove it, delete the event. |
| Times that overlap | This overlaps another time of this event on Tuesday at 20:00. |
| Changing a time with earlier changes | Changing the start, duration or repeat replaces previous changes to this and following events. |

## Project details and steps

Show **Draining**, the schedule name, **Depends on Dutch grammar**, **Earliest start** and **Spread evenly** only where applicable.

- Summary — **Deadline**, **Planned finish**, **Remaining**. Show deltas as **2 days early** or **3 days late**.
- If the plan is incomplete, use **Scheduled through** for the last scheduled date, if any. “Some steps couldn't be scheduled. The project has no estimated finish date yet.”
- **Steps** — show **Remaining**, **Next block**, **Deadline**. Use **Edit step**, **Add step** and **Completed steps (3)**. Reorder hint — “Drag to move this step, or press ↑ or ↓.”
- Empty — “Add a step to start planning this project.” Complete — “All steps completed.” When availability prevents all placement — “No available time matches this project's schedule and restrictions.”

### Add step and Edit step

| Field | Copy |
| --- | --- |
| Title | Up to 40 characters. Put additional details in the description. |
| Description (optional) · Duration (min) | No additional hint. |
| Allow splitting | The planner can divide this step into shorter blocks to fit the available time. |
| Minimum block duration (min) | Show only when splitting is allowed. |
| Track progress in units (optional) | Log progress in pages, exercises or another unit. The planner uses the estimated duration to schedule the work. |
| Total · Unit | Example values **100** and **pages**. |
| Earliest start · Deadline | Use the project date hints where these fields appear. |

When changing a unit with saved quantities, warn before saving. “Changing the unit will remove your recorded page counts. Time already worked will be preserved.” Use the old unit or “recorded quantities” when needed.

| Situation | Copy |
| --- | --- |
| Title too long | Use up to 40 characters. Put additional details in the description. |
| Duration too short | You've already completed 45 minutes of work. The duration must be at least 45 minutes. |
| Total too small | You've already completed 40 pages. Enter a total greater than 40. |
| Missing unit | Enter a unit, such as pages or exercises. |
| Missing amount | Enter the total number of units. |
| Delete step | Delete “Read chapter 4”? This will also delete its scheduled blocks and recorded progress. |

### Expanded step and Dates

> **40 of 100 pages completed** · 1 h 12 min remaining
>
> Estimated duration 2 h
>
> Dates Wed 6 Jan ├──┤ Fri 15 Jan from the project

Show the dates that hold for the step as an interval, with a mark at an end that is set and dots when one is open. Keep the dates short: leave out the year within half a year, and the time of a deadline at 23:59, which is the whole day. Name the ends **Earliest start** and **Deadline** in tooltips and for screen readers. Add “from the project” or “from “Review vocabulary”” after the dates when a limit isn't the step's own. Use **Any time** and **No deadline** for unset ones. In Week, **Edit** opens the description and the dates in place. In project details, **Edit step** has the same fields.

The editor uses **Dates**, **Earliest start**, **Deadline**, **Clear**, **Save changes**, **Cancel** and shows any tighter restriction in full next to the relevant field. Warnings explain what saving will change, also on the step form. Errors block invalid input.

| Condition | Example |
| --- | --- |
| Project starts later | This project starts on 12 January. |
| Earlier project deadline | The project is due on 15 January, so this step must be completed by then. |
| Earlier deadline on a later step | This step must be completed before “Review vocabulary”, which is due on 15 January. |
| Insufficient span | There are only 2 hours between these dates. This step requires 3 hours. |
| Past deadline | This deadline has passed. |
| Changing the start releases a fixed time | Saving will remove the fixed time of the block on Monday at 14:00. The planner will reschedule it. |
| Another edit is open | Save or cancel this edit first. |

Under **Scheduled work**, show **Block 2 of 3**, **Mon 11 Jan · 19:00–19:42** and **Open in week**. When several blocks remain, offer **Complete block** on the line of the next one, the block it completes. Use **Completed work (1)** for the history. Use **Unscheduled** when no time is assigned. Only show a warning about fixed times actually released by a change.

### Log progress

Use the same labels in Week and project details. Keep both input methods.

| Method | Input | Feedback |
| --- | --- | --- |
| Units, cumulative | Total pages completed | Previously completed · 40 pages. Entering 65 shows **25 more pages · 35 remaining**. |
| Time, this block only | Minutes worked in this block. In project details, which list several — Minutes worked in block 2. | **25 min worked · 35 min remaining** for a step with 60 minutes left. |

- **Resume** — **As soon as possible**, **In an hour**, **In two hours**, **Tomorrow**. “The planner will schedule the remaining work from this point onwards.” Hide when the step will be completed.
- **Save progress**, **Complete block**, **Complete step**, **Reopen block**, **Reopen step**. Only offer actions valid for the selected work. When blocked, say “Complete ‘Read chapter 4’ first.” or “Complete block 1 first.”
- Show real bounds in errors, such as “Enter a total from 41 to 100.” or “Enter a number from 5 to 55 minutes.”

## Week and Today

Use brief calendar labels. Explain a choice in the editor or at the point of action. **Add** offers **Event**, **Project** and **Step**. Use **New event**, **New project** and **New step** as headings, **More options** where available and the same field names as on the full forms. When no project exists, use “Create a project before adding a step.” with **Create a project** as the action.

- Today empty state — “Nothing else scheduled today.”
- **Now** for the current activity, **Fixed** for a manually fixed block, **Moved** for a changed event and **Incomplete** for uncompleted work whose scheduled time has passed.
- **Late** for work scheduled after its deadline, **Unscheduled** when no time could be assigned, **Overlap** for conflicts and **Completed** for recorded work. Explain ambiguous symbols through titles and accessible names.

### Energy

**Behaviour.** Use scheduled energy against the budget. The display never switches to a remaining balance.

| Situation | Display |
| --- | --- |
| Standard | Energy · 3 h / 5 h |
| Exhausted | Energy · 5 h / 5 h |
| Over budget | Energy · 6 h / 5 h · 1 h over |
| Zero budget with no energy scheduled | Energy · 0 h / 0 h |
| Unlimited | Energy · 3 h · Unlimited |
| Daily override | Energy · 3 h / 4 h · Custom |

**Energy budget** · **Monday 11 January**. Use **Budget (min)**, **Unlimited**, **Save changes** and **Restore default**.

> Draining activities count towards this budget. Overlapping time counts only once.

- Zero — “The planner won't schedule draining work automatically on this day. Fixed activities will remain.”
- If fixed commitments exceed the proposed budget — “Fixed activities already account for 5 hours. Your budget will be exceeded by 1 hour.”
- **Take day off** — “The planner will ignore your working hours and work calendar for this day. Invitations will remain.”

### Opening a block

Head the window with the path to the block — **Learn Dutch / Read chapter 4 / Block 2 of 3**, where the project and the step are links. Leave the block out when the step has only one. Lead with the block's own time and its status. Then show what holds for the whole step, a line each: **Description**, **Progress**, **Dates**. Put the actions last. Reuse **Dates** and **Log progress**. One **Edit** beside these lines (“Edit description and dates” to screen readers) opens the description and both dates together, with **Save changes** and **Cancel**. Say **No description** when there is none.

| State | Heading | Actions |
| --- | --- | --- |
| Automatic | Planned time | Set fixed time |
| Manually fixed | Fixed time | Change time · Schedule automatically |
| Completed | Recorded time | Correct time · Save time |

**Why this time?** is the label for the explanation control. Give the actual reason. Use the same accessible name and explanation for touch, keyboard and screen readers. Insert a named activity, date or quantity only if the planner knows it.

| Reason | Example |
| --- | --- |
| Earliest free time | This is the first available 45-minute block. |
| Availability | Your Evenings schedule begins at 19:00. |
| Excluded day | This project isn't scheduled on Mondays. |
| Earliest start | This step can't start before Tuesday at 14:00. |
| Dependency | “Read chapter 3” must be completed first. |
| Energy | Monday's remaining energy budget is too small for this block. |
| Energy with exact figures | Monday has 20 minutes of energy remaining. This block requires 45 minutes. |
| Balancing energy | Tuesday has less draining work scheduled. |
| Rest | Rest after “Dutch lesson” ends at 15:30. |
| Spread evenly | Work is spread evenly until the deadline. |
| Fixed time | You fixed this block at 14:00. |
| Avoiding rescheduling | This block starts within the next 2 hours, so the planner has kept its time. |
| Resuming | You chose to resume tomorrow. |

### Moving or resizing work

**Set fixed time** — **Date**, **Start time**, **Duration (min)**, **Change duration**. Show “Ends at 19:45.” Add the date for overnight work.

> The planner will keep this block at the selected time, even if your plan changes.

**Schedule automatically** — “The planner will choose a new time for this block if necessary.”

When a drag can move one block or delay the rest of the step, ask **What would you like to move?**

| Action | Consequence |
| --- | --- |
| Fix this block here | Other blocks may still be scheduled earlier. |
| Start remaining work here | No remaining work on this step will be scheduled before Monday at 14:00. |
| Cancel | No change. |

Show only relevant consequences before committing a change. Some previews require additional calculations. Use a qualitative warning if the exact amount is unavailable. Never apply project block duration warnings to events.

| Condition | Example |
| --- | --- |
| Dragging before the earliest start | This will also change the step's earliest start to 14:00. |
| Entering a fixed time before the allowed start | This is before the earliest start. Edit the step's dates first. |
| Late finish | This block will finish 30 minutes after the deadline. |
| Excess energy | This will exceed Monday's energy budget by 45 minutes. |
| Conflict | This block will overlap “Team meeting” by 30 minutes. |
| Short rest | This leaves 10 minutes of rest after “Dutch lesson”. Your settings require 30 minutes. |
| Resizing an upcoming block | The estimated duration of this step will increase from 2 h to 2 h 15 min. |
| Correcting completed time on an open step | The remaining work will decrease by 15 minutes. |

### Events and schedule hours

**Move**, **Edit time**, **Edit event**, **Skip this event** for editable events. **Edit time** opens the time of this block in **Edit event**. **Change hours**, **Skip these hours**, **Edit schedule** for availability. Only show skip and scope choices for repeating entries. Keep the scope wording identical in the form and after dragging.

| Apply changes to | One | From here | All |
| --- | --- | --- | --- |
| Event | This event | This and following events | All events |
| Event with several times | This event | This and following events at this time | All events at this time |
| Hours | These hours only | These and following hours | All repeating hours |

- Moved — “Originally scheduled for Monday at 17:00.” **Restore original time** — “This will restore the original start time and duration.”
- Overlap — “Overlaps with ‘Team meeting’.” When both are editable recurring events, add “Both events will remain scheduled. You can move, shorten or skip either event.” Only mention available actions.
- Synced event — **Open in Google Calendar**. Keep the original duration regardless of project block limits.
- Schedule — “Projects using this schedule can be planned during these hours.”
- When skipping the last working hours on a day — “Skipping these hours will also remove work calendar restrictions for this day. Invitations will remain.”

### Changes and Undo

Confirm the action first. Summarise the effects of replanning only when known. Offer **View changes** with columns **Step**, **Before**, **After** when there are affected steps. Offer **Undo** only for reversible changes.

- “Fixed ‘Read chapter 4’ at 19:00.” · **3 steps rescheduled · 1 step now late**
- “Monday's energy budget changed to 4 hours.” · **2 steps moved to Tuesday**
- “Progress saved.” · **65 of 100 pages completed**

## Settings

**Planner settings**

> Changes apply to the entire planner. Saving recalculates your plan.

Show the default beside an editable setting (“Default is 120 min”) only while its value is another one; that alone marks an override. Where an empty number restores the default, say “Leave a field blank to use its default.” Use literal numbers, including zero, and separate controls for unbounded values as specified in [Planner behaviour](planner-behaviour.md).

### Scheduling

| Setting | Copy |
| --- | --- |
| Maximum block duration · Duration (min) · Unlimited | The longest continuous block of project work the planner can schedule. |
| Avoid rescheduling within · Hours | The planner tries to keep blocks starting within the next 2 hours in place. Missed blocks and higher-priority work can still change the plan. |
| Avoid rescheduling within · 0 hours | The planner can reschedule upcoming work at any time. |

### Energy and rest

**Behaviour.** These hints assume the agreed energy rules. Use live values in the copy.

> Draining projects and events use energy and require rest. Other activities can be scheduled during rest.

| Setting | Copy |
| --- | --- |
| Daily energy budget · Duration (min) · Unlimited | The maximum time you want to spend on draining activities each day. Overlapping time counts only once. Fixed activities can exceed the budget. You can set a different budget for a single day in Week. |
| Daily energy budget · 0 min | The planner won't schedule draining work automatically. Fixed activities will remain. You can set a different budget for a single day in Week. |
| Rest per hour · Duration (min) | Allow 15 minutes of rest after each hour of draining activity. Rest is rounded up to the nearest 5 minutes. |
| Rest per hour · 0 min | Draining activities can be scheduled directly after one another. |
| Maximum rest duration · Duration (min) | Rest never lasts longer than 30 minutes, even after a long activity. |

Use **Example** for a collapsible live calculation. Headings are **Draining activity**, **Energy used**, **Rest required**. Energy used is set against the daily budget as in Week. With a 5-hour budget, 15 minutes per hour and a 30-minute maximum rest, a three-hour workshop uses **3 h / 5 h** of energy and requires **30 min** of rest. Every value follows the three settings above it while they are being edited. Do not flag or shorten the event.

### History

**Keep history for** · **Days** · **Keep indefinitely**

> Completed projects, past events and undo history are deleted automatically after this period. Projects in progress are always preserved.

For indefinite retention, omit the deletion sentence. Keep the exception visible in either state.

> Events imported from Google Calendar are kept for up to 7 days after they end.

When reducing the retention period — “Older history will be deleted during the next daily cleanup. Deleted history cannot be restored through Undo.”

### Week appearance

Use the live preview and retain the preset names. Remove hints that repeat the controls.

| Control | Options or endpoints |
| --- | --- |
| Pattern | None · Grain · Whisper · Thin lines |
| Pattern placement | Clouds · Bottom · Corner · Uniform |
| Cloud size | Small – Large |
| Cloud depth | Subtle – Deep |
| Colours | Single colour · Three colours |
| Intensity | Faint · Medium · Strong |

For **Clouds** only — “Clouds extend across neighbouring blocks and change each week.”

Use **Save changes** and **Restore defaults**. The reset applies to the settings above, leaving calendar connections and working hours alone.

> **Restore default settings?**
>
> Scheduling, energy, history and appearance settings will return to their defaults. The planner will recalculate your plan.

### Google Calendar

**Event invitations**

> Invite **planner@example.com** to an event to add it to your plan.
>
> Edit the event in Google Calendar or remove the planner from its guests to remove it from your plan. All-day invitations are excluded.

Insert the configured address. Show **Imported events**, **Last successful sync**, **Last attempt** when relevant and **Connection details**. Use **Never** when there has been no successful sync.

**Work calendar**

> The planner schedules projects around busy periods in your work calendar. Event titles and descriptions remain private.
>
> All-day events reserve the entire day. Meetings also imported by invitation count only once.

**Working hours** — “If the work calendar hasn't synced for more than an hour, the planner treats all working hours as busy.” Use **Save changes** for working hours and **Sync now** for calendars.

| State | Copy |
| --- | --- |
| Success | Calendars synced at 10:35. |
| Work calendar never synced | The work calendar hasn't synced yet. All working hours are treated as busy. |
| Failed within one hour of success | The last successful sync was at 10:35. The planner will use that information until 11:35. |
| More than an hour since success | The work calendar hasn't synced for over an hour. All working hours are treated as busy until syncing resumes. |
| No working hours selected | Using default working hours, Monday to Friday, 08:00–18:00. |

Show the relevant work-calendar warning in Week too, with a **Settings** link. Preserve known busy periods. For a disabled integration, use **Not configured** and **Setup instructions**. Keep configuration details inside the disclosure.

- Event invitations — “Set `GOOGLE_SERVICE_ACCOUNT_FILE` and `GOOGLE_CALENDAR_ID`. Give the service account ‘See all event details’ access.”
- Work calendar — “Set `GOOGLE_WORK_CALENDAR_ID` and use the same service account key. Share the calendar with ‘See only free/busy (hide details)’ access.”

## Year

> Ticks represent project blocks. Solid bars represent events.

Empty state — “No scheduled work or events to display for this period. To include an event, select ‘Show in year view’ when editing it.”

Keep graph labels compact. Use full dates in tooltips and accessible descriptions where space permits.

| Item | Example |
| --- | --- |
| Project | Learn Dutch · 4 January – 26 March 2027 · 32 blocks · Completed |
| Block | Read chapter 4 · Monday 11 January, 19:00 · Completed |
| Event | Winter holiday · 15 February – 21 February 2027 |

## Verification

Check plural forms, overnight times, actual dates and accessible labels in both Week and the project page. Verify dynamic explanations against the saved plan. Test the affected pages at 320 px, including expanded editors, long project names and warnings. Review text assertions and scheduling explanation fixtures alongside any wording changes.
