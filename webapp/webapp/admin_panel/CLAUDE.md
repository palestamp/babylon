# Admin

The admin (`/admin/`, owners = superusers only) is for accounts and access and the worker, never the apps' own data.

- `site.py`: `PanelSite`, whose `SECTIONS` is the whole menu, and `PanelAdmin`, the base of every section's admin; `people.py`: accounts, roles as checkboxes; `clients.py`: OAuth clients, "Disconnect". Elsewhere: `library/admin.py` (API tokens) and `tasks/admin.py` (schedules, task runs).
- A package that registers its own models must get a section or be unregistered (a test compares the registry with `SECTIONS`).
- New secrets are shown once by `PanelAdmin.show_once`, in the answer to the POST.
- Look: `webapp/templates/admin/` and `webapp/static/webapp/css/admin.css` (its own tokens, `site.css` isn't loaded there).
