# Training

A weightlifting tracker, used from a phone.

## Pages

- Today (`/training/`: continue the open session, or start the active program's next workout, another one or an empty session; recent sessions).
- A session (`/training/sessions/<pk>/`, phone-first: each ✓ saves its set at once, inputs empty with last time as a hint; skip / swap / add; finish shows a summary and the session stays editable; set actions answer HTMX with the row, exercise actions with the card).
- Plan (`/training/plan/`: programs and their rotation), the workout editor (`/training/workouts/<pk>/`) and the exercise catalogue; planning pages are `training-wide` (desk-first, still phone-safe).
- Interaction split: rare structural changes (programs, workouts, catalogue) are plain POST + redirect; the editor's cards answer HTMX with `partials/exercise_card.html` / `exercise_list.html`; Alpine holds only unsaved local state (a card's set rows, `static/training/js/training.js`, loaded before Alpine) and menus.
- Mobile-first: its pages and its own stylesheet `static/training/css/training.css` (44px touch targets, 16px inputs, widened only by `min-width` queries; a desk with a mouse, `(min-width: 768px) and (pointer: fine)`, gets compact controls); browser tests check the `mobile` viewport has no horizontal overflow.
- The planner's look: one paper sheet, Computer Modern titles over Inter text (the shared fonts in `site.css`) on the planner's 11/12/13/15 px scale, one step larger on a phone; no boxes or shadows: an exercise is a line down its left side, buttons are underlined words (`btn-primary` an ink outline), fields are blanks, lists sit between ink rules with hairlines between rows.

## Model

- A plan and a log kept apart (`models.py` docstring): plan `Program` (a rotation, one active) → `Workout` → `PlannedExercise` → `PlannedSet` (warm-up/working, a reps range, **no weight**); log `WorkoutSession` → `SessionExercise` → `SessionSet`.
- **Per person**: `Program.user` and `WorkoutSession.user` are the roots, every other row reaches its owner through them (`Owned.OWNER`), and every lookup goes through `.objects.of(user)` (`views/common.lifter`; another person's pk is a 404, `tests/test_ownership` walks every route); one active program and one open session per person (constraints); services that read a root take the user.
- The catalogue (`Exercise`, `ExerciseMuscle`) is shared: archiving hides for everyone, deleting only when nobody uses it. An `Exercise` in use is PROTECTed: archive it.
- A set is done when `done_at` is set; undone sets stay as planned-not-done.

## Services

- Logic in `services/planning.py` and `services/sessions.py` (`common.py`: `TrainingError`, `renumber`).
- `sessions.start_session` copies a workout into the session, and after that the two never touch: adding, skipping or swapping changes the session only, and deleting plan rows only clears the `workout`/`planned` links.
- Weight comes from history: `services/last_time.last_sets` (same exercise, same planned exercise first, n-th done set of the same type; three queries). `services/rotation.next_workout` follows what you did, nothing stored.

## Muscles and recovery

- An exercise has primary/secondary `ExerciseMuscle`s (15 fixed `Muscle` choices; `services/muscles.py`: `set_muscles`, `suggest` from a name-rule table, applied when an exercise is created and by the catalogue's "fill in").
- `/training/muscles/` shows recovery (body map from `services/body_map.py`), sets this week against 10–20 and an 8-week grid, and Today lists the suggested workout's recovering muscles.
- The plan page (each program, per rotation, and each workout) and the workout editor (reloaded on the `training-plan-changed` HX-Trigger) map planned working sets per muscle (`services/involvement.py`).
- Shapes come from a drawing per body (`body_map.DRAWINGS`: `services/body_male.svg`, `body_female.svg`, named by `data-muscle`, mapped in `body_map.NAMES`, a drawing may rename one view's area), the person's `Profile.body` (chosen on the muscles page; no row is male), drawn once a page by `{% body_map_defs body %}` and placed by `<use>`.
- The load is read from the log (`services/muscle_load.py`: done working sets × their exercise's muscles, two queries) and computed by `services/recovery.py`, pure (no Django, a test enforces it): a set counts 1 for a primary muscle and 0.5 for a secondary one; fatigue decays exponentially per muscle (`RECOVERY_HOURS` for a reference 6-set session, effort from the optional `SessionSet.reps_in_reserve`), ready below one set's worth.

## Access and roles

Needs `training.open_training` (on `Program.Meta`); each person sees only their own. Role "Training tenant" (`training/migrations/0007_roles`, described in `access.py`): `open_training` + `add_exercise`; never changes or removes a shared exercise; `find_or_create_exercise(may_create=)` refuses a new name without it.

## MCP tools (`mcp/tools.py`)

Read the caller's plan and the catalogue, build programs, workouts and planned exercises (ids `prog<n>`/`wo<n>`/`pe<n>`/`ex<n>`), every lookup `.objects.of(user)`. Each tool's arguments are a form (`mcp/forms.py`, mostly a page's form plus the row and position a call names) and every write a `services/planning.py` function (`edit_program`, `edit_workout`, `plan_exercise`, `edit_planned_exercise`, `add_exercise`, ...), so a rule lives once. The catalogue is only added to (`training_add_exercise` needs `add_exercise`; nothing renames, archives or deletes one); `planning.exercise_for(user, ...)` decides who may add or bring back (`change_exercise`) a named exercise; no sessions, no undo. Shared server rules: `webapp/webapp/mcp_server/CLAUDE.md`.

## Food
- `/training/meals/` is a private day view. Meal and MealKey are owned. Only a signed-in owner can see photos, edit totals, delete or rotate the one write-only key. A repeat event UUID for the same owner keeps the first capture.
- Shortcuts sends multipart POST to `/training/meals/capture/` (`Authorization: Bearer meal_…`, file `photo`, text `note`, optional UUID `event`). This endpoint ignores sessions. Key creation opts into AI separately from individual web submissions. A JPEG thumbnail lives in SQLite, so treat backups as private.
- Only the meal id is queued. A configured vision-capable `AI_MEAL_MODEL` with structured output and `run_worker` are needed for estimates. The worker conditionally updates pending rows, leaving corrections intact.
