---
paths:
  - "webapp/planner/templates/**"
  - "webapp/planner/static/**"
  - "webapp/planner/templatetags/**"
  - "webapp/planner/test_browser/**"
  - "webapp/planner/{views,urls,forms,dialogs,step_panel,actions,palette}.py"
  - "webapp/planner/services/{weekview,yearview,overview,label_week,previews,priorities,clouds,config}.py"
---

# The planner's pages

What they do is in `docs/planner-behaviour.md`, what they say in `docs/planner-copy.md`. Each script, template and layout module says at its top what it is for; this is what holds between them.

## Data and templates

- Week and year are pure layouts of the plan (`services/weekview.py`, `yearview.py`): no queries, and no JavaScript in the layout.
- The week has one dialog (`partials/week_dialog.html`), built anew for each block from data in the page: `dialogs.week_dialogs`, the `json_script` `week-dialogs` inside `#week-body`, so a swap replaces it. URLs, texts and which actions are offered are decided in that data: test them there (`tests/dialogs.py`), not in the browser.
- `event_page.py` is the data of an event's times in Edit event, each a line with a form (prefixes `time-first`, `time-<pk>`, `time-new-<n>`) inside the one form of the page; `editing.save_event` saves all of it as one change (`event-times.js`: new lines, and which are unsaved).
- What you do to a step is one panel for the week's dialog and the project's page: `step_panel.Panels` (data) → `partials/step_*.html` → `step-panel.js`. Change it once, and look at both pages. Placing a part by hand is offered in the week only.
- The short forms of the week (`quick_series`, `quick_step`) fill the pages' own forms with their defaults (`forms.with_defaults`), so a new field needs a default there.
- Where a form goes back to is `next`, honoured by `actions.next_url` only for paths inside the planner.

## Saving

- The week's scripts share `window.PlannerWeek`, the editors `window.PlannerEditors`. Changes are saved in the background and the answer replaces part of the page: `#week-body` in the week, `.series-page` on a project's page. Anything that has to survive that lies outside it (`today-view` is on `.week-page`).
- An editor posts with the header `X-Planner-Editor` (`actions.EDITOR`); a refusal is then a 422 with the error per field, and the editor stays open with what was typed.
- One editor is open at a time, and nothing else may throw a draft away: a new link, form or key that leaves it asks `PlannerEditors.held()` first.
- Before a block is fixed, `part_preview` says what it would run into (`services/previews.py`).

## Interaction

- Dragging uses pointer events, so touch works: a finger scrolls, and drags only what it held still first. Priorities and steps can also be moved from the keyboard.
- The week's top edge sets a start (which fixes a part, as a move does), its bottom edge only a length. A recurring event or hours ask for the scope (`one`, `following`, `all`).
- Pages fit 320px without scrolling sideways. Nothing depends on colour or pointing alone: the status is in the link's text or read aloud.

## Look

- `planner.css` is ink on paper plus one accent; its head comment and tokens (`--fs-*`: 11/12/13/15px) come first. Titles are Computer Modern, all other text Inter, both declared in the shared `site.css`.
- A series' colour is only its bar and the light tint of its week blocks. Colours come from `palette.py` through the `planner_colors` filters; check changes with `test_palette`. Old presets and undo snapshots resolve there, without a data migration.
- Three weights of button: `btn-primary` for what a form is for, `btn-default` for what else it does, `btn-link` for going places and for each line of a list.
- Use the shared parts: `forms.Days` for weekdays, `partials/field_when.html` for a date with its time, `partials/period_nav.html` for previous / next, `forms.ColorForm` for a colour.
- Forms have one order: what it is, a section per question, what is optional, then Save, Cancel and a quiet Delete at the far right.
- Patterns of the week's events are settings (`config.LOOKS`): data attributes on the page and one CSS rule per option. The options' numbers are stored, so add new ones at the end.

### Edit forms

Make it easy to scan the field names before reading the values. Across Planner edit forms, the editors of a step and the week's short forms included, put each main label directly above its field in upright semibold Inter (12px, `--fs-small`, weight 600, `--ink`). Keep values in regular Inter (12px, weight 400) with the usual hairline underline. Put hints immediately below the field in regular, muted text. Keep Computer Modern for section headings. On touch screens, fields are 44px high with 16px text, so that a finger hits them and a phone doesn't zoom in. A date and its time stand side by side, 290px wide together. A checkbox (`partials/field_check.html`) has no label above it: its words stand beside it in regular upright type, its hint below; a field that only matters when it is checked follows under that, with a label of its own.

#### Event schedule

When an event is, is edited in one place: each of its times is a line of **Edit event** that opens (`partials/event_time.html`), saved with the rest of the form, as the steps of a project are. Only **New event** has the same fields in its form. Keep them (`partials/event_schedule.html`) in one compact, left-aligned stack. Leave 20px between the following groups and 8px between rows of related controls within a group.

1. **Start** and **Duration (min)** share a row. Keep the date and time together, with the short duration field close beside them. On narrow screens, move duration below the pair.
2. **Repeat** uses a dropdown about as wide as the date field. For **Custom**, show the interval directly below it. Keep “Every” and “On” in regular type so the rule reads as a sentence. For weekly rules, place the shared weekday checkboxes on the next row with the first weekday aligned under the interval number. On narrow touch screens, put them below “On” at full width.
3. **Repeat until** lines up with **Start**. Give both date and time fields the same widths as their counterparts above.

Size controls to fit their contents. At 320px, keep all seven weekdays visible without horizontal scrolling.
