# Planner

A calendar planner with header tabs of its own (week, year, plan, settings) on the shared shell. This file holds what no single module tells you. **Modules, models and most functions have docstrings that say exactly what they do: read those, and don't repeat them here.**

Two rules load when a matching file is opened; read them yourself when you plan such a change without opening one:

- `.claude/rules/planner-pages.md`: templates, scripts, CSS, views, forms, the week's dialog
- `.claude/rules/planner-google.md`: the Google Calendar import and the work calendar

What the planner should do is in `docs/` (repository root), and **the document changes first, then the code**: `golden-rules.md` (what a right plan is, energy, rest, overlaps), `planner-behaviour.md` (what the pages do), `planner-copy.md` (what they say), `ui-writing-guide.md` (how to write).

## Where things are

| Where | What |
|---|---|
| `solver/` | The scheduling algorithm. Its package docstring explains how a plan is made and has the glossary (draining, light days, rest, pinned, no room, frozen, spread) |
| `services/scheduler.py` | Rows → `solver.Problem` → `Plan` joined back to models; `replan` / `settle` store it. (Not the background worker in `tasks/`) |
| `services/editing/` | Every change, a module per topic (listed in its docstring) |
| `actions.py`, `services/history.py`, `services/changes.py` | Undo, and the message of what a change did |
| `services/windows.py`, `amounts.py` | Whose limit counts for a step, moments in words; work counted in pages and the like |
| `services/config.py` | The settings: stored `Setting` rows win over the environment's defaults |
| `services/retention.py` | The nightly clean-up of what ended long ago |
| `rules/` | What a right plan is, as rules that any plan is held against |
| `mcp/` | The assistant's tools |

## The model in short

- One generic `Series`: a single event, a recurring one (rrule), a chain of ordered `Step`s, or `busy` (the work calendar). A step is placed as `StepPart`s.
- A recurring event's first time is in its `Series` row, further ones are `EventTime`s with skips and retimes of their own. Their occurrences have the event as `series`, so ask `Occurrence.timed` whose rule, skip or retime it is, never `series`. To the solver each is a series (ids from `EVENT_TIMES` down).
- A `Label` is no series: it says where chains may go and takes no time. Its times are in `Plan.label_times`, **apart from `Plan.occurrences`**, so what reads occurrences never meets one; what shows them reads `Plan.label_hours`. Only the solver lays them out as series (`is_label_time`, ids from `LABEL_TIMES` down). They are moved, skipped and retimed by the functions for events (`occurrences.Timed`).
- An occurrence is known by the start its rule gives it (`Skip.original_start`, `Occurrence.key`), never by where it was moved. A `Skip` with `moved_to == original_start` only has another length and is planned normally.
- **Pinned** is what was placed by hand: `StepPart.pinned`, or `Skip.moved_to` (singles too). The solver leaves it alone until it is unpinned, and it may overlap anything.
- A part with `no_room` takes no time: its start and end only say where it is drawn. Leave it out wherever occurrences mean time taken (`Occurrence.takes_time`).
- `Step.not_before` is the earliest start you chose, `pinned_not_before` the wait set by logging progress. Read them through `windows.own_start`.
- The solver knows a step's own deadline and the chain's. One inherited from a later step exists only on the pages (`windows.effective_deadline`), so a page can call a step late that the plan doesn't.
- "No limit" is spelled three ways: `max_block_minutes` 0, `max_daily_minutes` `config.UNLIMITED` (-1; its 0 means no draining work at all), `DayBudget.minutes` null (no row: the usual budget).

## Solver

- `solver/` is pure: plain dataclasses in and out, no Django (`test_solver` enforces it).
- Pages reuse the last plan of the process while the `solver.Problem` is equal, so **whatever the solver reads must be in `Problem`**, and a solved `Plan` is never changed.
- `test_plan_golden` compares a whole plan, explanations included, with `golden_plan.txt` / `golden_search.txt`. A refactor leaves them identical; after a deliberate change regenerate with `GOLDEN_UPDATE=1` and review the diff.
- `rules/golden.py` quotes `docs/golden-rules.md` word for word (`test_rules`): change the document, then the rule, then the solver. Rules know only what the user entered or sees (`world.py`), never how the solver works, and the solver never reads them.
- The solver doesn't keep every rule yet: `manage.py planner_rules` checks the stored plan, `test_rules_fuzz` random calendars (`FUZZ=10` for ten times as many; `YOURS` lists the rules only the user's own entries can break).

## Changing the plan

- Every write goes through `services/editing/` and ends in **one** `scheduler.settle` / `replan` (there are no signals); it returns the stored plan, so don't solve again for overlaps or messages (`test_settle`).
- Every writing view is `@action(label)`, and refusals go through `with refusals(request)`. It is one transaction: snapshot, edit, re-plan, `Revision`. The assistant's writes use the same `history.recorded`, and also read the rows they change inside it.
- A form view inside `@action` returns a `TemplateResponse`, so the page renders after the write lock is free. Keep network calls out of it too.
- A new model that holds what the user chose belongs in `history.MODELS`, or undo loses it; a step's field that `replan` rewrites belongs in `DERIVED_STEP`. Rows that end belong in `retention.py`.
- Finished work is history: never deleted by a change, never moved by a re-plan, never in the future. Steps finish in order.
- Events are never moved, shortened or skipped automatically: an overlap is reported and left to the user.
- What only makes a bad plan is a warning; only what can't be is refused.

## Wording

The pages never use the code's names (`test_wording`); the assistant's tools keep them (`INSTRUCTIONS` says what the pages call them).

| Code | Pages |
|---|---|
| chain; any other series | **project**; **event** |
| part | **block** |
| label; its times | **schedule**; **hours** |
| pinned part; unpinning it | **fixed time**; "Schedule automatically" |
| pinned occurrence | **moved** |
| `unplaceable`, `no_room` | **Unscheduled** |
| `not_before` | **earliest start** |
| a length | **duration** |
| finished | **completed** |

- Reasons and refusals are full sentences ("“Work” is scheduled until 18:00."), read on the pages and in the assistant's answers alike. Moments in them come from `solver/explain.Times` (`windows.times_now()` in the services), names are put in “ ” by `quoted`, lengths in words by `windows.lasting`.
- A start without a time is 00:00; a deadline or an end date without one includes that day.

## MCP tools

`tools.py` describes them, `reading.py` / `writing.py` / `what_if.py` do the work, and `forms.py` fills the pages' own forms from their arguments, so a rule of a form lives once. Shared server rules: `webapp/webapp/mcp_server/CLAUDE.md`.

## Access

Needs `planner.open_planner` (on `Series.Meta`), or the role "Planner user" (`access.py`); one person's data. Tests log in a superuser.
