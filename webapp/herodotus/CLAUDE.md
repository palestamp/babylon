# Herodotus

Historical events on a zoomable timeline, from antiquity to today. One timeline for everybody: whoever has `herodotus.open_herodotus` sees and edits all of it, nothing belongs to a person (the role "Herodotus user", `access.py`, grants it).

## Model

- `Event`: `continuous` (start and end) or `instant` (start only); `clean()` refuses any other type. The ISO text (`start_timestamp_iso`, years may be negative or beyond 9999) is what a person entered; `save` derives the integer `start_timestamp`/`end_timestamp` that sorting and filtering use, so never write those directly. Dates go through `datetime_ext.HistoricalDateTime`, never Python's `datetime` (it has no years before 1). Year 0 exists: 1 BC is 0000, 264 BC is -0263.
- `Canvas` (a view of the timeline) shows the events its `SavedSearch`es find, joined and ordered by `CanvasSavedSearch`; a canvas without searches shows none. `EventCanvasOption` draws an event as a marker on one canvas. Opening the page with no canvas at all makes a "Default Canvas".
- The search language (words, `title:"…"`, `#tag`, `between … and …`, and/or/not) is a Lark grammar in `query_parser.py` that gives a Django `Q`.

## API and access

- `/herodotus/api/` (`views.py`) is the only API built with Django REST Framework, configured in the project's `REST_FRAMEWORK`. Its views skip `LoginRequiredMiddleware` and `AppAccessMiddleware`, so the default permission class `access.CanOpenHerodotus` is what closes them: never set `permission_classes` on a view without it. `tests/test_access` walks every route.
- The page asks only for events in view that are long enough to see at that zoom (`min_duration_min`), so a short event is missing from a wide view on purpose.

## The page (`clients/herodotus`)

- TypeScript without a framework, built by Vite into `static/herodotus/` (not in git; the image and CI build it): `npm run build`, `npm run check` (types and unit tests). The template only gives it `#navigation`, `#app`, `#timeline`, the first canvas and the CSRF token.
- State lives in one store (`src/app/state/`): services call the API and dispatch actions, components read through selectors and never call the API; `architecture.test.ts` checks the import directions.
- Styles are in `src/styles/`; the end of `timeline.css` undoes what the shared `site.css` would change.
- Browser tests are in Python like every app's (`test_browser/`), partly against a fake API.
