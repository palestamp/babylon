"""The MCP tools. Each one answers a recurring question about the library in one or two calls.

Descriptions are read cold by Claude in every session, so they state units and values exactly.
The server only returns facts: it never ranks or recommends.
"""

import json
import typing as t
from types import SimpleNamespace

from graphql import OperationType, parse
from graphql.error import GraphQLError
from graphql.language import OperationDefinitionNode

from webapp.mcp_server.registry import Args, Tool

from ..access import KEEP_READING, USE_LIBRARY_API, reader
from ..graphql.schema import schema
from ..services import catalogue, matching
from ..services.book_status import OWNERSHIP_STATES
from ..services.catalogue import CatalogueError, Library, Row
from . import format as fmt

READ_SCOPE = "library:read"
WRITE_SCOPE = "library:write"

MAX_CHECK_ITEMS = 100
MAX_HISTORY = 50
REVIEW_CHARS = 600
GRAPHQL_MAX_CHARS = 15000  # about 5k tokens

# --- argument helpers -------------------------------------------------------


def _text(args: Args, key: str) -> str:
    value = args.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise CatalogueError(f'"{key}" must be text.')
    return value.strip()


def _texts(args: Args, key: str) -> list[str]:
    value = args.get(key)
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise CatalogueError(f'"{key}" must be a list of text values.')
    return value


def _number(args: Args, key: str, default: int, low: int, high: int) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise CatalogueError(f'"{key}" must be a whole number.')
    return max(low, min(value, high))


def _flag(args: Args, key: str, default: bool) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise CatalogueError(f'"{key}" must be true or false.')
    return value


# --- row formatting ---------------------------------------------------------


def _status(row: Row, month_only: bool = True) -> str:
    if not row.read:
        return "-"
    if row.finished is None:
        return "finished"
    return f"finished:{row.finished:%Y-%m}" if month_only else f"finished:{row.finished:%Y-%m-%d}"


def _snapshot_cells(library: Library, row: Row) -> list[object]:
    if row.in_vol:
        # a work is its book's: leaving author, lang, state and shelves out keeps a page within the token budget
        return [row.id, "", row.title, "", "", _status(row), "", "", row.in_vol]
    return [
        row.id,
        library.short_author.get(row.author, row.author),
        row.title,
        row.lang,
        row.state,
        _status(row),
        row.rating,
        "; ".join(row.shelves),
        "",
    ]


def _reading_note(library: Library) -> str:
    """A footer note for an account that sees no reading data (statuses, ratings and shelves are then blank)."""
    return (
        "" if library.reader is not None else " · reading data (status, rating, shelves) isn't shared with this account"
    )


SNAPSHOT_HEADER = ["id", "author", "title", "lang", "state", "status", "rating", "shelves", "in_vol"]


# --- library_snapshot -------------------------------------------------------


def library_snapshot(args: Args, user: t.Any) -> str:
    library = Library(reader(user))
    include_nested = _flag(args, "include_nested", True)
    rows = catalogue.snapshot(
        library,
        states=_texts(args, "states"),
        status=_text(args, "status"),
        shelves=[*_texts(args, "shelves"), *_texts(args, "subject")],
        language=_text(args, "language"),
        author=_text(args, "author"),
        include_nested=include_nested,
    )
    offset = fmt.parse_cursor(args.get("cursor"))
    page = rows[offset : offset + fmt.PAGE_ROWS]
    books = sum(1 for r in rows if not r.in_vol)
    footer = (
        f"{fmt.count(len(rows))} rows · {fmt.count(books)} volumes · {fmt.count(len(rows) - books)} works · "
        f"{fmt.count(sum(1 for r in rows if not r.in_vol and r.read))} finished{_reading_note(library)}"
    )
    lines = [fmt.tsv(SNAPSHOT_HEADER, (_snapshot_cells(library, r) for r in page)), footer]
    return "\n".join([*lines, *fmt.page_lines(len(rows), offset, len(page))])


# --- find / check_many ------------------------------------------------------


FIND_HEADER = ["id", "score", "matched", "author", "title", "lang", "state", "status", "rating", "note"]


def _hit_cells(library: Library, hit: matching.Hit) -> list[object]:
    row = library.by_id[hit.entry.id]
    notes = [library.where(row)] if row.in_vol else []
    if hit.also:
        notes.append("also " + ", ".join(f"{e.id} ({library.where(library.by_id[e.id])})" for e in hit.also))
    return [
        row.id,
        f"{hit.score:.2f}",
        hit.field,
        library.short_author.get(row.author, row.author),
        row.title,
        row.lang,
        row.state,
        _status(row),
        row.rating,
        "; ".join(notes),
    ]


def _closest(library: Library, hits: list[matching.Hit]) -> str:
    if not hits:
        return ""
    row = library.by_id[hits[0].entry.id]
    author = library.short_author.get(row.author, row.author)
    return f"closest: {author}, «{row.title}» ({row.state}, {row.id})"


def find(args: Args, user: t.Any) -> str:
    query = _text(args, "query")
    if not query:
        raise CatalogueError('Pass "query": an author, a title or both, in any script.')
    limit = _number(args, "limit", 10, 1, 50)
    library = Library(reader(user))
    hits = library.index.search(query, limit)
    if not hits:
        closest = _closest(library, library.index.search(query, 1, minimum=0.4))
        return f'No match for "{query}"' + (f"; {closest}" if closest else ".")
    footer = f"{len(hits)} matches{_reading_note(library)}"
    return "\n".join([fmt.tsv(FIND_HEADER, (_hit_cells(library, h) for h in hits)), footer])


CHECK_HEADER = ["item", "result", "id", "score", "author", "title", "state", "status", "rating", "note"]


def check_many(args: Args, user: t.Any) -> str:
    items = args.get("items")
    if not isinstance(items, list) or not items:
        raise CatalogueError('Pass "items": a list of {"author": ..., "title": ...}.')
    if len(items) > MAX_CHECK_ITEMS:
        raise CatalogueError(f"At most {MAX_CHECK_ITEMS} items per call; send the rest in another call.")
    library = Library(reader(user))
    rows: list[list[object]] = []
    totals = {"match": 0, "ambiguous": 0, "none": 0}
    for n, item in enumerate(items, start=1):
        if not isinstance(item, dict) or not (item.get("author") or item.get("title")):
            raise CatalogueError(f'Item {n} needs an "author" or a "title".')
        hits = library.index.lookup(str(item.get("author") or ""), str(item.get("title") or ""), minimum=0.4)
        strong = [h for h in hits if h.score >= matching.CANDIDATE_MIN]
        result = matching.classify(strong)
        totals[result] += 1
        if result == "none":
            rows.append([n, "none", "", "", item.get("author"), item.get("title"), "", "", "", _closest(library, hits)])
            continue
        for hit in strong[: 1 if result == "match" else 4]:
            row = library.by_id[hit.entry.id]
            note = _hit_cells(library, hit)[-1]
            rows.append(
                [
                    n,
                    "match" if result == "match" else "candidate",
                    row.id,
                    f"{hit.score:.2f}",
                    library.short_author.get(row.author, row.author),
                    row.title,
                    row.state,
                    _status(row),
                    row.rating,
                    note,
                ]
            )
    footer = (
        f"{len(items)} items · {totals['match']} matched · {totals['ambiguous']} ambiguous · {totals['none']} none"
        f"{_reading_note(library)}"
    )
    return "\n".join([fmt.tsv(CHECK_HEADER, rows), footer])


# --- reading_history --------------------------------------------------------


def reading_history(args: Args, user: t.Any) -> str:
    status = _text(args, "status")
    if status not in ("", "finished"):
        raise CatalogueError(
            f'Babylon records only finished reads for now, so status "{status}" has nothing; use "finished".'
        )
    since = catalogue.parse_since(_text(args, "since"))
    include_reviews = _flag(args, "include_reviews", True)
    limit = _number(args, "limit", 20, 1, MAX_HISTORY)
    library = Library(reader(user))
    events = catalogue.reading_events(library, since, include_reviews)
    offset = fmt.parse_cursor(args.get("cursor"))
    page = events[offset : offset + limit]
    header = ["date", "id", "author", "title", "lang", "pages", "rating", "review"]
    cells = []
    for e in page:
        review = e.review
        if len(review) > REVIEW_CHARS:
            review = f"{review[:REVIEW_CHARS]}… [truncated; full text: graphql_query reviews(bookId: {e.id[1:]})]"
        cells.append(
            [
                e.date.isoformat(),
                e.id,
                library.short_author.get(e.author, e.author),
                e.title,
                e.lang,
                e.pages,
                e.rating,
                review,
            ]
        )
    since_note = f" since {since.isoformat()}" if since else ""
    footer = f"{fmt.count(len(events))} finished reads{since_note}, newest first"
    return "\n".join([fmt.tsv(header, cells), footer, *fmt.page_lines(len(events), offset, len(page), "reads")])


# --- graphql_query ----------------------------------------------------------


def graphql_query(args: Args, user: t.Any) -> str:
    query = _text(args, "query")
    variables = args.get("variables")
    if not query:
        raise CatalogueError('Pass "query": a GraphQL query.')
    if variables is not None and not isinstance(variables, dict):
        raise CatalogueError('"variables" must be an object.')
    try:
        document = parse(query)
    except GraphQLError as error:
        raise CatalogueError(f"Invalid GraphQL: {error.message}") from None
    for definition in document.definitions:
        if isinstance(definition, OperationDefinitionNode) and definition.operation != OperationType.QUERY:
            raise CatalogueError(
                "Only queries are allowed here; this connection can't change the library with GraphQL."
            )
    # the resolvers read the caller from the request, as on the page (`graphql.types.reader_of`)
    context = SimpleNamespace(request=SimpleNamespace(user=user))
    result = schema.execute_sync(query, variable_values=variables, context_value=context)
    if result.errors:
        raise CatalogueError("GraphQL error: " + "; ".join(e.message for e in result.errors))
    text = json.dumps(result.data, ensure_ascii=False, separators=(",", ":"))
    if len(text) > GRAPHQL_MAX_CHARS:
        raise CatalogueError(
            f"The result is {fmt.count(len(text))} characters, over the {fmt.count(GRAPHQL_MAX_CHARS)} limit; "
            "ask for fewer fields or a smaller limit, and page with offset."
        )
    return text


# --- registry ---------------------------------------------------------------

INSTRUCTIONS = (
    "Library: the user's books. It is the source of truth for facts: what they own, have read, want, and what "
    "was rated or written about a book. You do the judging; the library tools never rank or recommend.\n"
    "Reading data (read status, ratings, reviews, shelves) is the signed-in person's own; an account without it "
    "sees those columns blank, and reading_history and graphql_query only appear for accounts allowed them.\n"
    "Ids: b<n> is a book (a volume the user has or had), w<n> is a work inside a book. "
    "Ownership state is explicit and never inferred: owned, given away, read-not-owned, wanted.\n"
    "Use find for 'do I own X?', check_many to drop books already known before suggesting them, "
    "library_snapshot for candidates (e.g. states owned, status unread) and reading_history for recent taste."
)

_STATES_HELP = (
    "owned = bought and still on the shelf; given away = sold; read-not-owned = read but never bought; "
    "wanted = never bought and not read."
)

TOOLS: list[Tool] = [
    Tool(
        name="library_snapshot",
        description=(
            "The library as compact tab-separated rows, one per book (volume, id b<n>) and one per work inside a "
            "book (id w<n>, in_vol = its book). Columns: id, author (surname), title, lang (ISO 639-1), state, "
            "status, rating (whole stars 1-5, average of the book's reviews), shelves (Babylon lists, separated by "
            "'; '), in_vol. A work row leaves author, lang, state, rating and shelves as '-': they are those of "
            "the book named in in_vol. state is one of: " + ", ".join(OWNERSHIP_STATES) + f" ({_STATES_HELP}) "
            "status is '-' for unread or 'finished:YYYY-MM' (month of the last read). Ownership is never inferred: "
            "use state, not the shelves. All filters are optional and combine with AND. A footer gives counts; "
            "when it says 'truncated: true', call again with the next_cursor value to get the rest."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "states": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(OWNERSHIP_STATES)},
                    "description": "Only rows in these ownership states (default: all).",
                },
                "status": {"type": "string", "enum": ["finished", "unread"], "description": "Only read or unread."},
                "shelves": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Only books on any of these lists, e.g. 'Next Reads'.",
                },
                "subject": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Same as shelves: lists double as subjects (e.g. 'Psychoanalysis').",
                },
                "language": {"type": "string", "description": "Two-letter ISO 639-1 code, e.g. 'ru'."},
                "author": {"type": "string", "description": "Author name in any script; every word must match."},
                "include_nested": {"type": "boolean", "description": "Include works inside books (default true)."},
                "cursor": {"type": "string", "description": "next_cursor from the previous page."},
            },
        },
        handler=library_snapshot,
        scope=READ_SCOPE,
    ),
    Tool(
        name="find",
        description=(
            "Look up books and the works inside them by free text: an author, a title or both, in any script "
            "(Гоголь = Gogol = Gogol'), ignoring case, diacritics, ё/е and word order. Returns ranked matches with "
            "columns id, score (0-1), matched (title, author or author+title), author, title, lang, state, status, "
            "rating, note. note says where a work lives ('in b88: ...') or that the same title also exists "
            "elsewhere. Several close candidates are all returned: ask the user rather than guess. Translated "
            "titles are not matched: search by the title as stored. Use this to answer 'do I own or have I read X?'."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "e.g. 'Platonov Котлован' or 'Kotlovan'."},
                "limit": {"type": "integer", "description": "Most matches to return (default 10, at most 50)."},
            },
            "required": ["query"],
        },
        handler=find,
        scope=READ_SCOPE,
    ),
    Tool(
        name="check_many",
        description=(
            f"Check up to {MAX_CHECK_ITEMS} books at once against the library, e.g. a batch of candidate "
            "recommendations. Per item: result 'match' (one clear hit), 'candidate' (several rows for an ambiguous "
            "item: ask the user), or 'none' (not in the library; note may name the closest). Columns: item (1-based "
            "position), result, id, score, author, title, state, status, rating, note. Matching is the same as find. "
            "A footer counts matched, ambiguous and none."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"author": {"type": "string"}, "title": {"type": "string"}},
                    },
                    "description": "Each item needs an author, a title or both.",
                }
            },
            "required": ["items"],
        },
        handler=check_many,
        scope=READ_SCOPE,
    ),
    Tool(
        name="reading_history",
        description=(
            "Finished reads, newest first, with the rating (whole stars 1-5) and the review text, so you can judge "
            "recent tone and taste. Columns: date (YYYY-MM-DD), id, author, title, lang, pages, rating, review "
            "(cut at 600 characters with a pointer to the full text). Only finished reads are recorded for now "
            "(no DNF or in-progress). A footer counts all reads; when it says 'truncated: true', call again with "
            "the next_cursor value."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "since": {"type": "string", "description": "A date (2026-04-01) or an age ('6 months', '2 weeks')."},
                "status": {"type": "string", "enum": ["finished"], "description": "Only 'finished' exists for now."},
                "include_reviews": {"type": "boolean", "description": "Include review text (default true)."},
                "limit": {"type": "integer", "description": f"Reads per page (default 20, at most {MAX_HISTORY})."},
                "cursor": {"type": "string", "description": "next_cursor from the previous page."},
            },
        },
        handler=reading_history,
        scope=READ_SCOPE,
        permission=KEEP_READING,
    ),
    Tool(
        name="graphql_query",
        description=(
            "Escape hatch: run a read-only GraphQL query for questions the other tools don't cover. Mutations are "
            "rejected. Fields are camelCase. Schema: books(search, owned, sold, read, list, limit, offset) { id title "
            "author isbn publisher publishYear firstPublishYear languageCode numberOfPages description goodreadsId "
            "purchaseDate purchasePrice saleDate salePrice (prices in cents) isOwned isSold isRead averageRating "
            "latestReviewDate reviews { id rating review dateRead } works { id title read numberOfPages dateRead } "
            "lists { name slug } recommendations { similarityScore recommendedBook { title } } }; book(id); "
            "reviews(bookId, limit, offset) { rating review dateRead }; works(bookId, limit, offset); lists { name "
            "slug }; list(slug) { name books { title } }. `search` takes the library search syntax, e.g. "
            "'#own @fiction'. "
            "Results over about 5k tokens are refused, never cut: ask for fewer fields or page with limit and offset."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "variables": {"type": "object"},
            },
            "required": ["query"],
        },
        handler=graphql_query,
        scope=READ_SCOPE,
        permission=USE_LIBRARY_API,
    ),
]
