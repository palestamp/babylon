# Library

Books, reviews, lists, reading stats, search, recommendations, the GraphQL API and the library's MCP tools.

## Layout

- `models.py`: `Book`, `Review`, `Work`, `List`/`ListAssignment`, `BookEmbedding`, `BookRecommendation`, `ImageData`.
- `services/`: business logic (`book_events`, `book_lifecycle`, `library_stats`, `book_search`, `semantic_recommender`, `lists`, ...). Keep views thin; put new logic here.
- `views/` (one module per area: books, works, lists, reviews, images, stats, jobs; names re-exported in `__init__`) + `urls.py`; forms are ModelForms with Bootstrap classes from `BootstrapFormMixin`; templates in `templates/library/` (`partials/` for HTMX fragments); layout in the shared `webapp/static/webapp/css/site.css`, the look (the planner's: paper, ink, one accent, Babylon CM titles) in `static/library/css/library.css`, all under `.library`, the sheet `base.html` puts around `library_main` (`library_class`: `library-wide` for browsing and graphs, `library-form` for a form).
- `graphql/`: read-only Strawberry API at `library/api/graphql/` (token or session auth; GraphiQL in dev; the only API; needs `library.use_library_api`, so the owner's only, and its reading fields are the caller's own via `types.reader_of`). Resolvers prefetch so queries stay constant per request; a resolver that returns another model's rows gives them `optimize(queryset, info)` in its prefetch (see `List.books`), else their own hints are lost.
- Adding a book (`NewBookForm`) needs a title or an ID with lookup on, checked again before saving; a failed task links back to the form refilled from its arguments (`?draft=`, the starter only). An ISBN the library has (`services/isbn`: either length, however written) is offered instead of added, in the view and again in the worker after the lookup; `another_copy` allows it. Likely matches by author and title across scripts (`services/suggestions`, on `matching`) are offered on the add page and under a search that found nothing (`book_suggestions`, loaded after a pause); they never block or merge. The scanner (`static/library/js/isbn-scanner.js`) owns the one camera stream it hands to ZXing.
- Graphs follow "Graphs" in the root CLAUDE.md through `static/library/js/c-library-chart-theme.js` (colours, `endLabels` for the names of lines, `monthBar` for the width of a month's bar); a chart's key is in its `.chart-note`.
- The book list's address, count, filters and results always say one search: a first-page fragment replaces the address and carries the filters and count out-of-band; a further page brings only books. `static/library/js/book-list.js` keeps the place (card, offset, pages loaded) in the history entry and loads the pages back on return, and publishes the selection bar's height as `--selection-bar`, which whatever sits at the bottom of the page keeps clear of.
- `#by:list` sorts by the reader's own order in the search's first `@list` (the "next reads" chip uses it). Adding books from the catalogue answers with the toast plus the list picker and the books' chips out-of-band.
- One opened form is one submission (hidden `submission` token; the progress id hashes user and fields), so a double tap or Back-and-submit leads to the same task. `TaskProgress.book` is set in the transaction that saves the book: a retry (`task_retry`, manual) resumes what may be missing, and an older attempt (`result_id`) writes nothing.
- `tasks.py`: `add_book`, the only task started by a person (`services/task_progress.py`; see `webapp/tasks/CLAUDE.md`).

## Domain model

- A book is **purchased** (`purchase_date` set), **owned** (purchased and not sold) or **sold** (`sale_date` + `sale_price`, in cents like `purchase_price`; forms take and show euros through `forms.EurosField`, and 0 is a gift, NULL unknown). Defined once in `ownership.py` (`purchased_q` / `owned_q` / `sold_q`, optional relation prefix such as `"book__"`) and exposed as `Book.objects.purchased()/owned()/sold()`. Use them instead of hand-written `purchase_date__isnull` / `sale_date__isnull` filters. `#own` and `#sold` in search use them too.
- Sold books stay in the library (dimmed) but leave owned size, pages and unread value. They still count as read, and total spent is net of sale proceeds.
- `services/book_lifecycle.py` (`BookLifecycle`) holds the rules for owned / unread / left-the-backlog on a given day (a book leaves the backlog once: first read or sold unread, whichever is first; a same-day read counts as read). `services/library_stats.py` only aggregates on top of it, and `services/stats_page.py` only assembles the context for the stats page (`library_cost_graph` in `views/stats.py`). Change the rules in the lifecycle, not in individual stats. The shelf over time (`get_shelf_timeline`) is a snapshot per changed day, owned = read + unread, never replayed events; reads of unknown length count as finished but add no pages (`FinishedRead.pages` 0).
- The reading budget (`services/reading_budget.py`, off without `READING_BUDGET_START`) is display-only on the stats page: finished reads earn pages x rate x a hidden HMAC factor into a hidden pot, released on random paydays; purchases subtract, sales refund. Recomputed from data, nothing stored; keep the pot out of the UI (it would reveal each factor).
- Book "events" (purchase, read, sold) are synthetic: `services/book_events.py` builds them from model fields and `partials/book_event.html` renders them. A new event type needs both. A `Review` is one read (a date is enough); one opened form logs one read (`services/reviews.log_read`, `Review.submission`), and removing it (`review_delete`) needs no clean-up, everything being recomputed. Works are ticked on the book page (`partials/works_checklist.html`: the wanted state is sent, only out-of-band pieces come back, so the control and its focus stay); the works editor holds what everyone shares. A book with some works read and no review is `#started` (the "continue" chip) and still unread.

## Access, roles and per-person reading data

- Needs `library.open_library` (on `Book.Meta`). Roles (`migrations/0036_roles`, described in `access.py`): "Library visitor" (`open_library`: the catalogue only) and "Library tenant" (adds and edits books and works, never deletes; `keep_reading`).
- **Reading data is per person**, the owner's included: `Review.user`, `List.user` (slug unique per user) and `WorkRead(user, work, date_read)` (no read flag on `Work`; `Work.objects.with_reads(reader)` annotates `read`/`date_read`), all through `.objects.of(reader)`, where `reader = access.reader(user)` is the pk of someone with `keep_reading` or `None` (sees nothing).
- Every service reading reviews, reads or lists takes that `reader` (`Book.objects.search(q, reader)`, `with_stats`, `load_lifecycles`, the `library_stats` functions, `catalogue.Library`).
- The stats page has a reading section (`keep_reading`, one's own reads) and a library section (cost, counts, budget; `view_library_stats`), computed only when shown.

## MCP tools (`mcp/`, read-only)

`services/catalogue.py` turns the library into rows (a constant number of queries, filtered in memory) and `services/matching.py` does the cross-script fuzzy lookup (`LibraryIndex`). Ownership state (owned / given away / read-not-owned / wanted) is `ownership_state_expr()` in `services/book_status.py`. A library tool returns facts only, never a ranking. Permissions: `reading_history` needs `keep_reading`, `graphql_query` needs `use_library_api`; tools build `Library(reader(user))`, so reading columns are the caller's own, blank for a visitor. Shared server rules: `webapp/webapp/mcp_server/CLAUDE.md`.

## Gotchas

- `Book.save` is plain: no network. Callers trigger side effects explicitly after saving, outside any transaction, and only when the field changed: `book_images.refresh_cover(book)` (one download for thumbnail + border color; when `image_link` changed) and `book_embedder.refresh_embedding(book)` (OpenAI; when `embedded_values` changed). Both log failures instead of raising; without `OPENAI_API_KEY` embedding is skipped silently.
- Cover blobs live in `ImageData` (SQLite). Any queryset whose books render `thumbnail_url`/`cover_url` must use `Book.objects.with_cover()` (or `defer_cover_blobs(prefix)` when joining through a relation), else each book triggers a query loading both full images. Templates use the annotated `avg_rating` (and `image_updated_at` for cover urls), not `average_rating()`.
- Embeddings are stored as unit-length float32 BLOBs (`BookEmbedding.set_vector`); `SemanticRecommender` does one NumPy matrix product. Viewing a book never writes: recommendations are regenerated when the book's embedding changes (`BookEmbedder`, skipped if `input_hash` is unchanged; lists are each person's, so they are not an input) or via the `generate_recommendations` command / button.
- `#about:"text"` in search is semantic (`services/semantic_search.py`): the query is embedded (one OpenAI call, LRU-cached), compared with the process-cached `embedding_index()` (reloaded when `BookEmbedding` count/`updated_at` change; only the current `AI_EMBEDDING_MODEL`), and `Book.objects.search` turns the hits into `semantic_score` ranking. `BookSearch.query` never calls the network: callers pass `semantic={text: {id: score}}` (negated `#about` is looked up too, to exclude, but doesn't rank). Without a key or on failure a term matches nothing. `SemanticRecommender` compares through the same index, so only vectors of the current model; after changing `AI_EMBEDDING_MODEL` run `generate_embeddings`, then `generate_recommendations --force`. A bulk write of embeddings must set `updated_at` (the index's version).
- All OpenAI access goes through `services/ai/` (`get_client`, `embed`, `complete`; settings `OPENAI_*` / `AI_*`; prompts in `ai/prompts.py`, with book data only in the user message). It raises `AIUnavailable` for a missing key or a failed call; check `ai_enabled()` before offering AI features. `BookEmbedder.generate_embeddings_batch` sends one request per `AI_EMBEDDING_BATCH_SIZE` books. Tests patch `library.services.ai.client.OpenAI` and use `override_settings(OPENAI_API_KEY=...)`.
- Set `BABYLON_CONTACT_EMAIL` for the Open Library User-Agent.
- Text search runs on `book_fts`, a raw SQLite FTS5 table (migration 0028) that SQL triggers keep in sync with books and works (migration 0035 rebuilt it; list names are each person's, so they are not indexed: `@slug` searches one's own lists). Django doesn't know the table: making another field searchable needs a migration that recreates the triggers and reindexes. `ё` is folded to `е` in the index (and in `BookSearch._fts_match`) because the tokenizer doesn't.
- Migrations that make SQLite rebuild `library_book` (constraints, most AlterFields) break the `book_fts` triggers: drop them first and recreate after, as in migration 0030. `Book.language_code` is NULL, `""` or two lowercase letters (CheckConstraint); `populate.models.to_language_code` maps names/ISO codes to it, unknown → `None`.

## Tests

All under `tests/` except browser tests (`test_browser/`, builders in `browser.py`); builders `make_book`, `make_review`, `make_list` in `tests/factories.py`. Kinds: **domain/service** tests per module (`test_stats`, `test_lists`, `test_search`, ...), **view/HTMX** tests via the Django client (`test_views_*`, `test_list_views`, `test_book_edit`), **GraphQL** (`test_graphql`), **offline external-service** tests with OpenAI/HTTP patched (`test_openai_services`, `test_populate*`, `test_recommender`), **command/backup** tests, **query budgets** (`test_query_budgets`) and **browser** tests (opt-in). Tests log in a superuser.

## GraphQL samples

`POST /library/api/graphql/` with `Authorization: Token <token>` (made in the admin or with `generate_api_token`; a person has one working token per purpose, `ApiToken.same_purpose`) or a session. Fields are camelCase; `books` takes `search` (library search syntax), `owned`, `sold`, `read`, `list` (slug), `limit`, `offset`.

```bash
curl -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"query": "{ books(owned: true, limit: 5) { title author averageRating reviews { rating dateRead } lists { slug } } }"}' \
  http://127.0.0.1:8000/library/api/graphql/
```

```graphql
{ books(search: "#own @fiction") { id title isOwned isSold isRead } }   # search string
{ book(id: 1) { title works { title numberOfPages } recommendations { similarityScore recommendedBook { title } } } }
{ lists { name slug } }
{ list(slug: "favourites") { name books { title } } }
{ reviews(bookId: 1) { rating review dateRead } }
```

- Books from `Book.objects.with_cover()` are in `FETCH_RAISE` mode: a relation that wasn't joined (or a cover blob) raises instead of loading lazily; join or prefetch it.
