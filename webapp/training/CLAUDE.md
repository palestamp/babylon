# Training

A weightlifting tracker, used from a phone.

## Pages

- Four tabs (`base.html`): training, macros (the meals), measurements and stats, with tighter type on a phone (`training.css`) so they fit on one line. Training's own pages (today, plan, training load, exercises) are the second row, `partials/training_nav.html`; a page of another tab empties the `training_tab` and `training_nav` blocks and fills its own tab's.
- Today (`/training/`: continue the open session, or start the active program's next workout, another one or an empty session; recent sessions).
- A session (`/training/sessions/<pk>/`, phone-first: each ✓ saves its set at once, inputs empty with last time as a hint; skip / swap / add; finish shows a summary and the session stays editable). Numbers typed but not ticked live only in the page, so an action answers with no more than it changes: the set's row (also + set and remove), the new exercise's card, a skipped or swapped card, a refusal's message; progress or the summary come along out-of-band; a card's requests queue (`hx-sync`) and finish waits for them.
- Plan (`/training/plan/`: programs and their rotation), the workout editor (`/training/workouts/<pk>/`) and the exercise catalogue; planning pages are `training-wide` (desk-first, still phone-safe).
- Interaction split: rare structural changes (programs, workouts, catalogue) are plain POST + redirect; the editor's cards answer HTMX with `partials/exercise_card.html` (add appends one; move and remove answer only the order, `training-plan-order`, and `training.js` rearranges, so open editors keep their rows); Alpine holds only unsaved local state (a card's set rows, `static/training/js/training.js`, loaded before Alpine) and menus.
- Mobile-first: its pages and its own stylesheet `static/training/css/training.css` (44px touch targets, 16px inputs, widened only by `min-width` queries; a desk with a mouse, `(min-width: 768px) and (pointer: fine)`, gets compact controls); browser tests check the `mobile` viewport has no horizontal overflow, and `test_browser/test_narrow.py` the editor at 320px and with larger text, and `assert_accessible`. Text is never `--faint` (too pale: it is for lines); use `--muted`.
- The planner's look: one paper sheet (on a phone the whole page, without a frame), Computer Modern titles over Inter text (the shared fonts in `site.css`) on the planner's 11/12/13/15 px scale, one step larger on a phone; no boxes or shadows: an exercise is a line down its left side, buttons are underlined words (`btn-primary` an ink outline), fields are blanks, lists sit between ink rules with hairlines between rows.

## Model

- A plan and a log kept apart (`models.py` docstring): plan `Program` (a rotation, one active) → `Workout` → `PlannedExercise` → `PlannedSet` (warm-up/working, a reps range, **no weight**); log `WorkoutSession` → `SessionExercise` → `SessionSet`.
- **Per person**: `Program.user` and `WorkoutSession.user` are the roots, every other row reaches its owner through them (`Owned.OWNER`), and every lookup goes through `.objects.of(user)` (`views/common.lifter`; another person's pk is a 404, `tests/test_ownership` walks every route); one active program and one open session per person (constraints); services that read a root take the user.
- The catalogue (`Exercise`, `ExerciseMuscle`) is shared: archiving hides for everyone, deleting only when nobody uses it. An `Exercise` in use is PROTECTed: archive it.
- A set is done when `done_at` is set; undone sets stay as planned-not-done.

## Services

- Logic in `services/planning.py` and `services/sessions.py` (`common.py`: `TrainingError`, `renumber`).
- `sessions.start_session` copies a workout into the session, and after that the two never touch: adding, skipping or swapping changes the session only, and deleting plan rows only clears the `workout`/`planned` links. `SessionExercise.original` keeps the exercise the plan had (`sessions.origin` says added / instead of; unknown for old rows without it).
- Session changes (`services/sessions.py`) re-read the row inside their transaction, never trusting the instance passed in; `Conflict` answers with the fresh card (the log form posts `item` and the `exercise` it showed). No swap or skip once a set is done, no kind change once anyone has lifted the exercise.
- Times: a set filled in after its visit was finished gets `finished_at` (and `muscle_load` reads a later stamp as that); a visit counts wholly in the week it started. Finishing with nothing done asks (discard, or keep it, which advances the rotation); a session without a set for `LEFT_OPEN` asks when it ended; a finished one's end can be changed.
- Weight comes from history: `services/last_time.last_sets` (same exercise, same planned exercise first, n-th done set of the same type; three queries). `services/rotation.next_workout` follows what you did, nothing stored.

## Muscles and recovery

- An exercise has primary/secondary `ExerciseMuscle`s (15 fixed `Muscle` choices; `services/muscles.py`: `set_muscles`, `suggest` from a name-rule table, applied when an exercise is created and by the catalogue's "fill in").
- `/training/muscles/` ("training load") shows recovery (body map from `services/body_map.py`), sets this week against 10–20 and an 8-week grid, and Today says what the log knows of the suggested workout's muscles (`partials/readiness.html`). Nothing is called ready without a set in `RECOVERY_WINDOW` ("no recent sets"), unmapped exercises are named, and times are rough (`roughly`; exact ones are in a details).
- The plan page (each program, per rotation, and each workout) and the workout editor (reloaded on the `training-plan-changed` HX-Trigger) map planned working sets per muscle (`services/involvement.py`).
- Shapes come from a drawing per body (`body_map.DRAWINGS`: `services/body_male.svg`, `body_female.svg`, named by `data-muscle`, mapped in `body_map.NAMES`, a drawing may rename one view's area), the person's `Profile.body` (chosen on the muscles page; no row is male), drawn once a page by `{% body_map_defs body %}` and placed by `<use>`.
- The load is read from the log (`services/muscle_load.py`: done working sets × their exercise's muscles, two queries) and computed by `services/recovery.py`, pure (no Django, a test enforces it): a set counts 1 for a primary muscle and 0.5 for a secondary one; fatigue decays exponentially per muscle (`RECOVERY_HOURS` for a reference 6-set session, effort from the optional `SessionSet.reps_in_reserve`), ready below one set's worth.

## Access and roles

Needs `training.open_training` (on `Program.Meta`); each person sees only their own. Role "Training tenant" (`training/migrations/0007_roles`, described in `access.py`): `open_training` + `add_exercise`; never changes or removes a shared exercise; `find_or_create_exercise(may_create=)` refuses a new name without it.

## MCP tools (`mcp/tools.py`)

Read the caller's plan and the catalogue, build programs, workouts and planned exercises (ids `prog<n>`/`wo<n>`/`pe<n>`/`ex<n>`), every lookup `.objects.of(user)`. Each tool's arguments are a form (`mcp/forms.py`, mostly a page's form plus the row and position a call names) and every write a `services/planning.py` function (`edit_program`, `edit_workout`, `plan_exercise`, `edit_planned_exercise`, `add_exercise`, ...), so a rule lives once. The catalogue is only added to (`training_add_exercise` needs `add_exercise`; nothing renames, archives or deletes one); `planning.exercise_for(user, ...)` decides who may add or bring back (`change_exercise`) a named exercise; no sessions, no undo. Shared server rules: `webapp/webapp/mcp_server/CLAUDE.md`.

## Measurements
- `/training/measurements/` (the "measurements" tab; `/training/body/` is the muscle map's figure): one `CheckIn` a day with an optional weight, `CheckInMeasure`s (cm, by `Part`) and `CheckInPhoto`s (front, side, back). The tab is the history; `measurements/new/` adds to its day and never replaces a photo (`PhotoTaken`, checked in the save's transaction; `partials/on_day.html` shows what the chosen day has), the edit page is the whole day (an emptied field is removed). Photos are chosen together (`photos`) and each posts the view it shows (`views`, in the same order; `kept_<pk>` for one the day has, empty to remove it): `photoPicker` in `training.js`. Photos stay until deleted, are only served to their owner and never go to the AI.
- Uploaded photos, these and the meals', go through `photos.PhotoField` / `PhotosField` (small JPEG, no metadata, HEIC accepted).

## Stats
- `/training/stats/?weeks=13|26|52` adds up the log, the diary and the check-ins (`services/stats.py`: read once, summed by week in Python). `services/charts.py` is the geometry, pure, in percent; `partials/chart.html` draws it as HTML and SVG, and `chart` in `training.js` only says the value pointed at. Every chart is one series in ink.
- A visit is a session with a done set. A day of food counts once it is over and only if each of its meals has numbers. A week without food is unknown, not zero. No change is called good or bad.

## Macros
- `/training/meals/` (the "macros" tab) is a private day view, by `Meal.eaten` (`logged` is when it was recorded; the AI reads `eaten` from the note, relative to `logged`, unless `eaten_by_hand`). Only a signed-in owner sees photos, edits, deletes or rotates the one write-only key (shown once, in the answer to its POST). A repeat event UUID for the same owner keeps the first capture.
- Editing (`Edit`) saves only the fields the person changed, each compared with its hidden initial value: an estimate may arrive while the form is open. `Meal.source` says where the numbers came from (kept apart from `status`, which a request changes): a changed note or photo drops a pending request and makes estimated numbers `stale` (not counted, in stats too, until kept or estimated again); typed ones stay. The page's add form (`views/meals.Add`, any day; numbers given are never sent to the AI) is apart from Shortcuts' `Capture`; a refused form shows the day again with it open. The polling that replaces `#meal-results` waits while a row's menu or form is open (`data-busy`). A meal without a note is named by what the AI saw (`views/meals.Row`).
- Shortcuts sends multipart POST to `/training/meals/capture/` (`Authorization: Bearer meal_…`, file `photo` (JPEG, PNG or HEIC), text `note`, optional UUID `event`) and speaks the answer's `message`. This endpoint ignores sessions. Key creation opts into AI separately from individual web submissions. A small JPEG lives in SQLite, so treat backups as private; `purge_meal_photos` deletes it 90 days after the meal was logged (`PHOTOS_KEPT`), so a meal may have neither photo nor note.
- Every estimate goes through `services/meals.request_estimate`: it makes a `MealEstimate` (the daily limit counts these, `AI_MEAL_DAILY_LIMIT` per person) and queues its id. The worker updates a meal only while it is pending for that request (`asked`), so corrections and newer requests win (an answer for a dropped request is `superseded`, its cost kept); a pending meal older than `STUCK_AFTER` can be asked for again. Needs a vision model with structured output (`AI_MEAL_MODEL`) and `run_worker`.
- `MealEstimate` keeps tokens and cost (at `AI_MEAL_*_PRICE` of that day), also after its meal is deleted; the admin's "AI spending" (`admin.py`) shows them by day (following the list's filters) and by meal, never what was eaten, and which "waiting" ones were cut off (`services/meals.stuck`; they keep their place in the daily limit). Compare `requested_at` with `day_start(date)`, never `__date`.
