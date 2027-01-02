---
paths:
  - "webapp/planner/google/**"
  - "webapp/planner/services/{google_sync,work_sync,work_calendar}.py"
  - "webapp/planner/management/commands/sync_google_calendar.py"
  - "webapp/planner/tests/test_{google_client,google_convert,google_pages,google_sync,work_calendar}.py"
---

# The planner's Google Calendar import

Two read-only sources, read by a service account (`GOOGLE_SERVICE_ACCOUNT_FILE`, no OAuth consent). How each works is in the docstrings of `services/google_sync.py` (invitations, `GOOGLE_CALENDAR_ID`), `services/work_sync.py` and `services/work_calendar.py` (the work calendar, `GOOGLE_WORK_CALENDAR_ID`, free/busy only), and `google/convert.py` (what is imported).

- **Never let a failure read as free time.** Any error, also inside a good answer, fails the whole read of the work calendar; once the last good read is too old (`TRUSTED`), working hours are taken instead (`Occurrence.assumed`) and `Plan.warning` says so on the pages and in the MCP answers.
- Google owns an imported series: `editing.common.local_only` refuses changes of time and occurrences, and only `LOCAL_FIELDS` can be changed or are brought back by undo. Syncs write no `Revision`.
- "Google's rows" are `models.IMPORTED` (one: `Series.imported`), which covers the invitations and the one `busy` series. Undo, the invitations' full sync and `SeriesForm` leave the `busy` series alone.
- The sync and the nightly clean-up must leave out the same things (`retention.synced_cutoff`), or they take turns making and deleting them.
- Read first, then write in one transaction: no network call while the database is locked. `google/convert.py` stays pure.
- The two syncs fail on their own (`google_sync.sync_all`); each has its `GoogleSync` row with its last good read and last error.
- Writing the plan back to Google isn't built (`StepPart.google_event_id` / `google_etag` are reserved for it). Showing titles of the work calendar was built and reverted: busy time only.
- A new environment variable needs the matching change in the runtipi-appstore repo.
