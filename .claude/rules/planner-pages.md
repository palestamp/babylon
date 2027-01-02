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
