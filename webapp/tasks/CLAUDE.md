# Background work

One system, Django's Tasks: `@task` functions in `<app>/tasks.py` (JSON arguments), `.enqueue(...)` from anywhere, stored by `django_tasks_db` (`TASKS`) and run one at a time, by priority, by `manage.py run_worker` (`worker.py`: its own process, started by the Docker entrypoint; needed in dev too, `--once` for one round). It fails tasks a restart cut off; they are never run again. Tests call `webapp.harness.run_tasks()`.

- **Scheduled**: a task without arguments listed as a `Schedule` in its module's `SCHEDULES` (found by `webapp/background.py`, so no app imports another; safe to repeat, returns a short text, fails by raising); this app keeps a `ScheduledTask` row for each, changed only in `/admin/tasks/`, and `scheduling.py` enqueues what is due (`enqueue` judges the row as re-read inside its transaction; lists use `last_results`, one query).
- **Started by a person**: `library/services/task_progress.py`: `start(user, task, ...)` keeps a `TaskProgress` (owner, messages, an error for people), the view redirects to `library/tasks/<id>`, which polls `task_status` (HTMX) and `HX-Redirect`s when done; the task works inside `reporting(id)` and returns `outcome(...)`; status and errors are the task result's. Only book creation (`library/tasks.py`: `add_book`, which binds the posted form again) uses it.
- `planner/services/scheduler.py` is something else: it plans the calendar.
- Admin: `admin.py` (schedules, task runs); see `webapp/webapp/admin_panel/CLAUDE.md`.
