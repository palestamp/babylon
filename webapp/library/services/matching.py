"""Fuzzy lookup of books and works by author and title, across scripts and spellings.

Text is folded (case, diacritics, ё/е), Cyrillic is transliterated and Latin spelling
variants are collapsed, so "Гоголь", "Gogol" and "Gogol'" give the same token. Matching is
then by token (exact, prefix or near-miss), so word order and missing words don't matter.
Translated titles are not matched: that needs stored variants of the title.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher

SEARCH_MIN = 0.5  # lowest score `search` returns
CANDIDATE_MIN = 0.6  # lowest score `lookup` returns
MATCH_MIN = 0.85  # a lone candidate at or above this is a match, not a guess
AMBIGUITY_MARGIN = 0.1  # a second candidate this close to the best makes the result ambiguous

_CYRILLIC = {
    **dict(
        zip(
            "абвгдежзиклмнопрстуфхцчшщыэюяіїєґў",
            ["a", "b", "v", "g", "d", "e", "zh", "z", "i", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f"]
            + ["kh", "ts", "ch", "sh", "shch", "y", "e", "yu", "ya", "i", "yi", "ye", "g", "u"],
            strict=True,
        )
    ),
    "ь": "",
    "ъ": "",
    "й": "i",
}
_OTHER = {"ł": "l", "ø": "o", "đ": "d", "æ": "ae", "œ": "oe", "ß": "ss"}
# Spelling variants of one sound collapse to one placeholder; the order matters (longest first)
_DIGRAPHS = (("shch", "S"), ("sch", "S"), ("sh", "S"), ("zh", "Z"), ("ch", "C"), ("kh", "H"), ("ts", "C"), ("ph", "f"))
_SINGLES = str.maketrans({"c": "k", "q": "k", "y": "i", "j": "i", "w": "v"})
_NON_WORD = re.compile(r"[\W_]+")
_REPEATS = re.compile(r"(.)\1+")


def fold(text: str) -> str:
    """Lowercase, without diacritics (ё → е, й → и), with punctuation as single spaces."""
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = "".join(_OTHER.get(c, c) for c in text)
    return _NON_WORD.sub(" ", text).strip()


def _collapse(word: str) -> str:
    """One neutral spelling for the variants of a Latin word (kh/h, y/i/j, ks/x, doubled letters...)."""
    for digraph, placeholder in _DIGRAPHS:
        word = word.replace(digraph, placeholder)
    return _REPEATS.sub(r"\1", word.replace("x", "ks").translate(_SINGLES))


def skeleton_tokens(text: str) -> tuple[str, ...]:
    """Tokens of `text` in a script- and spelling-neutral form."""
    latin = "".join(_CYRILLIC.get(c, c) for c in fold(text))
    return tuple(_collapse(word) for word in latin.split())


def token_similarity(query: str, token: str) -> float:
    """1 for equal tokens, a bit less for a prefix or a near miss, 0 for different ones."""
    if query == token:
        return 1.0
    if len(query) >= 3 and token.startswith(query):
        return 0.92
    if len(query) < 4 or len(token) < 4:
        return 0.0
    ratio = SequenceMatcher(None, query, token).ratio()
    return ratio if ratio >= 0.8 else 0.0


@dataclass(frozen=True)
class Entry:
    """A book (`b12`) or a work inside one (`w34`, with its book's id)."""

    id: str
    book_id: int
    author: str
    title: str
    is_work: bool = False

    @property
    def author_tokens(self) -> tuple[str, ...]:
        return skeleton_tokens(self.author)

    @property
    def title_tokens(self) -> tuple[str, ...]:
        return skeleton_tokens(self.title)


@dataclass(frozen=True)
class Hit:
    entry: Entry
    score: float
    field: str  # where the query matched: "title", "author" or "author+title"
    also: tuple[Entry, ...] = ()  # the same author and title elsewhere (e.g. inside a collection)


def _best(query_tokens: Iterable[str], expansions: dict[str, dict[str, float]], tokens: Iterable[str]) -> list[float]:
    """For each query token, the best similarity to any of `tokens`."""
    present = set(tokens)
    return [max((s for t, s in expansions[q].items() if t in present), default=0.0) for q in query_tokens]


class LibraryIndex:
    """Entries by token, so a query only scores the entries that share a (similar) token."""

    def __init__(self, entries: Iterable[Entry]) -> None:
        self.entries = list(entries)
        self._tokens = [(e.author_tokens, e.title_tokens) for e in self.entries]
        self._by_token: dict[str, list[int]] = {}
        for i, (author, title) in enumerate(self._tokens):
            for token in {*author, *title}:
                self._by_token.setdefault(token, []).append(i)
        self._expanded: dict[str, dict[str, float]] = {}

    def _expand(self, query: str) -> dict[str, float]:
        """Indexed tokens that `query` stands for, with their similarity."""
        if query not in self._expanded:
            found = {query: 1.0} if query in self._by_token else {}
            for token in self._by_token:
                close = token not in found and token[0] == query[0] and abs(len(token) - len(query)) <= 3
                if close and (similarity := token_similarity(query, token)) > 0:
                    found[token] = similarity
            self._expanded[query] = found
        return self._expanded[query]

    def _candidates(self, query_tokens: Iterable[str]) -> set[int]:
        return {i for q in query_tokens for token in self._expand(q) for i in self._by_token[token]}

    def _score(self, tokens: tuple[str, ...], query_tokens: list[str]) -> tuple[float, int]:
        """(coverage of the query tokens by `tokens`, how many of `tokens` were matched)."""
        expansions = {q: self._expand(q) for q in query_tokens}
        best = _best(query_tokens, expansions, tokens)
        matched = {t for q in query_tokens for t in tokens if expansions[q].get(t)}
        return (sum(best) / len(query_tokens) if query_tokens else 0.0), len(matched)

    def search(self, query: str, limit: int = 10, minimum: float = SEARCH_MIN) -> list[Hit]:
        """Entries matching free text (any mix of author and title words), best first."""
        query_tokens = list(dict.fromkeys(skeleton_tokens(query)))
        if not query_tokens:
            return []
        hits = []
        for i in self._candidates(query_tokens):
            author, title = self._tokens[i]
            coverage, matched = self._score(author + title, query_tokens)
            title_coverage, title_matched = self._score(title, query_tokens)
            title_whole = title_matched >= len(set(title)) > 0 and title_coverage > 0
            score = min(1.0, 0.8 * coverage + 0.1 * matched / len(author + title) + 0.1 * title_whole)
            if score >= minimum:
                _, author_matched = self._score(author, query_tokens)
                field = "author+title" if author_matched and title_matched else "title" if title_matched else "author"
                hits.append(Hit(self.entries[i], score, field))
        return self._finish(hits, limit)

    def lookup(self, author: str, title: str, limit: int = 5, minimum: float = CANDIDATE_MIN) -> list[Hit]:
        """Entries for an author and title as given by the user, best first (either may be empty)."""
        author_q = list(dict.fromkeys(skeleton_tokens(author)))
        title_q = list(dict.fromkeys(skeleton_tokens(title)))
        if not author_q and not title_q:
            return []
        hits = []
        for i in self._candidates(title_q or author_q):
            e_author, e_title = self._tokens[i]
            a_cov, _ = self._score(e_author, author_q)
            t_cov, t_matched = self._score(e_title, title_q)
            t_precision = t_matched / len(e_title) if e_title else 0.0
            title_score = 0.85 * t_cov + 0.15 * t_precision
            if not title_q:
                score = a_cov
            elif not author_q:
                score = title_score
            else:
                score = 0.7 * title_score + 0.3 * a_cov
            if score >= minimum:
                field = "author+title" if a_cov and t_cov else "title" if t_cov else "author"
                hits.append(Hit(self.entries[i], score, field))
        return self._finish(hits, limit)

    @staticmethod
    def _finish(hits: list[Hit], limit: int) -> list[Hit]:
        """Best first, with the same author and title (a book and its copy as a work) merged into one hit."""
        hits.sort(key=lambda h: (-h.score, h.entry.is_work, h.entry.book_id, h.entry.id))
        merged: dict[tuple[tuple[str, ...], tuple[str, ...]], Hit] = {}
        for hit in hits:
            key = (hit.entry.author_tokens, hit.entry.title_tokens)
            if (first := merged.get(key)) is None:
                merged[key] = hit
            else:
                merged[key] = Hit(first.entry, first.score, first.field, (*first.also, hit.entry))
        return list(merged.values())[:limit]


def classify(hits: list[Hit]) -> str:
    """ "match" for one clear hit, "ambiguous" for several close ones or a weak one, "none" for no hits."""
    if not hits:
        return "none"
    best = hits[0].score
    if best >= MATCH_MIN and (len(hits) == 1 or hits[1].score < best - AMBIGUITY_MARGIN):
        return "match"
    return "ambiguous"
