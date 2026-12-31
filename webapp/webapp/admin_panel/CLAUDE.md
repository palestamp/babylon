# Admin

The admin (`/admin/`, owners = superusers only) is for accounts and access, the worker and AI spending, never the apps' own data.

- `site.py`: `PanelSite`, whose `SECTIONS` is the whole menu, and `PanelAdmin`, the base of every section's admin; `people.py`: accounts, roles as checkboxes; `clients.py`: OAuth clients, "Disconnect everyone" (one person is disconnected from their own page). Whether a login works, until when and what it reaches is said once, in `mcp_server/clients.py` (as the OAuth provider judges it) and `auth.effective_scopes`. Elsewhere: `library/admin.py` (API tokens), `tasks/admin.py` (schedules, task runs) and `training/admin.py` (what the meals' AI estimates cost, not the meals).
- There is always an owner who can log in (`last_usable_owner`: active, with a password): the change form, deleting and Django's password page all check it inside their transaction.
- People shows what each account opens and why (`webapp.access.opened_by`, kept in step with `can_open`); every app has a role.
- A package that registers its own models must get a section or be unregistered (a test compares the registry with `SECTIONS`).
- The overview says which release runs and since when (`webapp/release.py`): the version from `pyproject.toml`, the time from `release.json` beside the database, which the Docker entrypoint writes only when the version changed (a restart keeps the time; development has none).
- New secrets are shown once by `PanelAdmin.show_once`, in the answer to the POST; a form that makes one loads `submit-once.js`, so a double click can't hide the first.
- Look: `webapp/templates/admin/` and `webapp/static/webapp/css/admin.css` (its own tokens, `site.css` isn't loaded there).
- Narrow screens: below 768 px the tabs become a menu (`<details>`, no script); below 1080 px every list's rows become blocks with a label per value (`labelled` in `tags.py`, used by our copy of Django's `change_list_results.html`: compare it when Django is upgraded).
