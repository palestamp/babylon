# Planner

A calendar planner, a separate app from the library: its own header tabs (week, year, series, settings) on the shared shell `webapp/templates/app_base.html`, reached from Home (`/`); it uses the shared `BootstrapFormMixin` from `webapp/forms.py`. The owner's own description of what a right plan is lives in `how-it-works.md`.

## Model and solver

- One generic `Series` (single / recurring rrule / chain of ordered `Step`s) with a priority.
- **`solver/`** is the scheduling algorithm, pure (plain dataclasses in: `Problem` of `SeriesSpec`/`StepSpec`/`PartSpec`/`OccurrenceChange`/`Retime`/`Limits`; out: `Plan` of `Event`/`Placement` keyed by id; no Django, `test_solver` enforces it). Its package docstring explains how a plan is made (`pipeline.place_events`, then `chains.Server`: chains by deadline, priority, age; light days that still meet the deadlines, laid out by `layout.py`; then single parts improved; `write.py` writes it down with the reasons) and the glossary (draining, light days, rest, pinned, frozen, spread).
- **`services/scheduler.py`** is the database side: `load()` rows → `problem_from` → `solver.solve` → joined back to models for pages (`Plan.occurrences` with `.series`/`.step`), and `replan()` stores step times and `StepPart`s; it must run after every write (no signals). `record_moves()` collects the steps a re-plan moved and `views.reports_moves` turns them into the "Plan updated" message. (Not to be confused with the background worker in `tasks/`.)
- `test_plan_golden` compares a whole plan, explanations included, with `golden_plan.txt` / `golden_search.txt`: a solver refactor must leave them identical; after a deliberate change regenerate with `GOLDEN_UPDATE=1` and review the diff.
- **`rules/`** says what a right plan is and holds any plan against it: `golden.py` is `how-it-works.md` point by point, as Python functions that quote it word for word (`test_rules` enforces that, so change the document first, then the rule, then the solver); `rulebook.py` is how a rule is written and checked; `world.py` is what rules can talk about: only what the user entered or sees, nothing about how the solver works. The solver never reads them and doesn't keep all of them yet: `manage.py planner_rules` checks the stored plan, and `test_rules_fuzz` random calendars (`FUZZ=10` for ten times as many): `YOURS` lists the rules only your own entries can break, and `right_plans.py` shows that the rules can all be kept at once.

## Rules that matter when writing

- Moving a step = setting `Step.pinned_not_before`. Finished work is history (never deleted). Finishing a part or step means it ended when ticked (`editing.set_done`); steps finish in order.
- What you placed by hand is **pinned** and the solver leaves it alone until you unpin it:
  - a part (`StepPart.pinned`, set only by "move to" or the week's drag and drop; only pinned and finished work of the chain stays in order, so a pin is refused only across those; never trimmed, also when its step gets shorter);
  - or an occurrence (`Skip.moved_to`, singles too; `Skip.duration_minutes` is a resized one, which for a part changes the step's `duration_minutes`; a length-only `Skip` has `moved_to == original_start` and is planned normally).
- Pinned time may overlap anything (the move reports what it overlaps). An event always stays at its time: under a higher priority, partly or wholly, it reports `overlaps` for the user to resolve (never shortened or left out automatically).
- Any unfinished part can be pinned, and the steps before a pin in the chain never go after it (the rest of its own step may): what doesn't fit has **no room** (`StepPart.no_room`): late, takes no time, start/end only place its red block right before the pin, never refused, yours to resolve; skip it wherever occurrences mean time taken. Chains adjust around it, events never move.
- An unpinned part whose time has begun is planned again from now (unless `freeze_hours` holds it).
- `max_block_minutes` limits a part of any chain, `max_daily_minutes` and `rest_minutes_per_hour` only `draining` ones (also a setting: `freeze_hours`).
- A day may have its own daily budget (`DayBudget`, minutes, 0 = no draining work; no row = the usual setting, a value equal to it stores none): `Limits.days` → `Bounds.energy(day)` in the solver, `world.limits.energy(day)` in the rules. Set from the † control in the week's day heads (`editing.set_day_budget`, `planner:day_budget`); in undo snapshots, past days purged with the history.
- A recurring event's time changes for `one` / `following` / `all` occurrences (`editing.place_occurrence`, like `place_part` for a part: a start, a length or both, both posted to `planner:place`, which answers with the week it moved to; `scope` posted by the week dialog, drag and resize, which ask via a chooser): `following` stores a `SeriesRetime` (shift and length from an occurrence's rule start on, read by `solver/recurrence.slots`), `all` rewrites the series (start, `BYDAY`, `until`, re-keys its `Skip`s); `Skip.original_start` is always the rule start (`Occurrence.key`), and one-off changes are kept.
- Steps are re-arranged with `editing.move_step_to` / `add_step(after=)` (places renumbered densely; steps up to the last one with finished work are a fixed prefix). A step's title is at most `STEP_TITLE_LENGTH` (checked by `StepForm`, only when new or changed; references go in the description).

## Writing path: editing, actions, history

- Pages (series list, series, steps) call `services/editing/` (a package, one module per topic: write, then one `scheduler.settle`, which returns the stored plan, so a change solves once, also for its overlaps; `test_settle` holds it).
- Every writing view is `@action(label)` (`actions.py`: undo, the moves message, POST only unless `form=True`; refusals through `with refusals(request)`).
- `services/history.py` saves what you chose (`capture()`: series with `depends_on`, steps, parts, skips, settings) as a `Revision` when its `fingerprint` (without what `replan` rewrites) changed, keeps the last 30, and `undo` restores it with the original ids and re-plans (an Undo button in the message, Cmd/Ctrl+Z, no redo).
- History is not kept forever: `services/retention.py` (`purge_planner`, nightly) deletes what ended more than `history_days` ago (completed chains, never one in progress; past single and ended recurring events; old `Skip`s and `Revision`s), so snapshots stay small.

## Pages

- `/planner/` is the week (where the planner opens; the old `/planner/week/` redirects there) and `back()` falls back to it; `/planner/series/` is the series overview (`views.series_list`: one row per series with Next and a late / can't-place Status, no day list; single events that are over are left out; Google's events are folded under a closed "Synced events" line, `partials/series_row.html` shared by both tables).
- The week and the year share one switch, `partials/period_nav.html` (← previous · this week/year · next →).
- Week blocks open a panel (`partials/item_dialog.html`) and the series page has its own `⋯` menus: actions act on `scheduler.next_part_pks` (first unfinished part of each chain's first open step) and forms carry a `next` path that `actions.next_url` honours only for `/planner/...`.
- The week page is a pure layout of the same plan (`services/weekview.py`: 06:00-24:00, block size proportional to duration, no JavaScript; a card leads with its name (`Block.name`, the step for a chain), then time, then chain, and CSS container queries decide how many whole lines fit).
- The year page (`/planner/year/`, `?month=YYYY-MM`) shows the 12 months from the shown one on like a month view with weeks for days (`services/yearview.py`, pure): one unbroken run of weeks, five to a row, each month named on the week that opens it (a week is the month's of its Thursday), the last row filled up. Every chain is a bar from its first part to its last; a single or recurring event only with `Series.show_on_year` (a holiday), a bar per run of weeks. Bars stack in lanes and carry on into the next row, the time taken is a darker mark inside; a red now line runs through the current week; hovering lights up all of a series' bars through `:has` rules the page writes per series.
- Priorities are edited as dense rows in the Priorities block of `/planner/settings/` (posted to `/planner/priorities/`, whose GET redirects there; `services/priorities.py`: `place` moves a series onto a row or into a new one and renumbers N..1); the global settings are a table on `/planner/settings/` (`services/config.py`: stored `Setting` rows win over the environment defaults, read once per plan).
- Own stylesheet (`static/planner/css/planner.css`: ink on paper plus one accent; a series' colour is only its bar and a light tint of its week blocks, titles in Computer Modern, all other text in Inter (both shared: declared in `site.css` as "Babylon CM" / "Babylon UI", files in `webapp/static/webapp/fonts/`; `--ui`, Inter cut to Latin; the `--fs-*` tokens are an 11/12/13/15 px scale, ranked by weight and tone; italics are synthesised). Words that recur are marks (`partials/draining.html` a dagger †, `partials/google.html` a blue g), the word kept in the tooltip and for screen readers.

## Google Calendar import

- Events the user invites a dedicated Google account (`GOOGLE_CALENDAR_ID`) to become **read-only** series (`Series.google_event_id`, `.imported`); a service account the calendar is shared with reads it (`GOOGLE_SERVICE_ACCOUNT_FILE`, `google-auth`, no OAuth consent).
- `google/client.py` is `events.list` over `webapp/http_client`; `google/convert.py` is pure (Google JSON → `Imported`: rule without UNTIL/COUNT, exceptions/EXDATEs as `Skip`-shaped changes; all-day, self-organized, declined and special events left out); `services/google_sync.py` reads first (sync token; a full read from yesterday when there is none or on 410; every touched recurring event read again whole by iCalUID), then writes in one transaction and re-plans; no `Revision`.
- Google owns an imported series: `editing.common.local_only` refuses changes of time and occurrences, `save_series` only takes `LOCAL_FIELDS` (priority, draining, colour, show on year), `history.restore` brings back only those for it and leaves its `Skip`s alone.
- Runs as a scheduled task, via `manage.py sync_google_calendar` or "sync now" on `/planner/settings/` (`GoogleSync` keeps the token and the last error). Writing the plan back to Google is not built (`StepPart.google_event_id`/`google_etag` are reserved for it); a new env var needs the runtipi-appstore change.

## MCP tools (`mcp/`)

`tools.py` describes them, `reading.py`/`writing.py`/`what_if.py` do the work, `forms.py` holds each tool's arguments as a form (like training's) and fills the pages' own forms from them. Read the plan, series, steps and free time; `planner_what_if` solves with series added/removed and saves nothing; writes go through `services/editing/` and `history` like a page action (label ends "(by the assistant)", `planner_undo`). Ids are `s<n>`/`t<n>`/`p<n>`, times local `YYYY-MM-DD HH:MM`. Shared server rules: `webapp/webapp/mcp_server/CLAUDE.md`.

## Access

Needs `planner.open_planner` (on `Series.Meta`); one person's data. Tests log in a superuser.
