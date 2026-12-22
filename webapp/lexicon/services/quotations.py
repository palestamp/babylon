"""Where else a word turns up: the quotations given for other words, found with the full-text index over the examples
(`lexicon_example_fts`, rebuilt by the import). For a rare word this shows far more of how it is used than its own
entry does."""

from dataclasses import dataclass

from django.db import connections

CANDIDATES = 300  # matches looked at, so that a common word costs no more than a rare one
SHOWN = 5
MODERN = 1800  # quotations from here on come first: easier to read
LONG = 300  # characters; longer ones come after
_START, _END = "\x02", "\x03"  # around each match, from `highlight`


@dataclass
class Seen:
    parts: list[tuple[str, bool]]  # the quotation in pieces: (text, is it the word)
    ref: str
    lemma: str  # the entry it was quoted for
    pos: str


def _pieces(marked: str) -> list[tuple[str, bool]]:
    first, *others = marked.split(_START)
    pieces = [(first, False)]
    for other in others:
        match, _, after = other.partition(_END)
        pieces += [(match, True), (after, False)]
    return [(text, hit) for text, hit in pieces if text]


def seen_in(database: str, key: str, words: list[str]) -> list[Seen]:
    """Quotations holding any of `words`, from entries other than those keyed `key`."""
    phrases = " OR ".join(f'"{word.replace(chr(34), chr(34) * 2)}"' for word in dict.fromkeys(words))
    with connections[database].cursor() as cursor:
        cursor.execute(
            "SELECT found.marked, e.ref, x.lemma, x.pos FROM ("
            " SELECT rowid, highlight(lexicon_example_fts, 0, char(2), char(3)) AS marked FROM lexicon_example_fts"
            " WHERE lexicon_example_fts MATCH %s LIMIT %s) found"
            " JOIN lexicon_example e ON e.id = found.rowid JOIN lexicon_entry x ON x.id = e.entry_id"
            " WHERE x.key != %s AND e.ref != ''"
            " ORDER BY CASE WHEN e.year >= %s THEN 0 WHEN e.year IS NULL THEN 1 ELSE 2 END, length(e.text) > %s, e.id"
            " LIMIT %s",
            [phrases, CANDIDATES, key, MODERN, LONG, SHOWN * 4],
        )
        rows = cursor.fetchall()
    seen: dict[str, Seen] = {}  # one quotation often serves several entries
    for marked, ref, lemma, pos in rows:
        seen.setdefault(marked, Seen(_pieces(marked), ref, lemma, pos))
    return list(seen.values())[:SHOWN]
