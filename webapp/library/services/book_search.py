import json
import logging
import re
from datetime import date
from enum import Enum
from functools import lru_cache
from typing import Any

from django.db import connection
from django.db.models import Field, Q
from django.db.models.expressions import RawSQL

from ..ownership import owned_q, sold_q

logger = logging.getLogger(__name__)


class TokenType(Enum):
    TERM = 1
    AND = 2
    OR = 3
    NOT = 4
    LPAREN = 5
    RPAREN = 6


class QueryToken:
    """Optimized token class using __slots__ to reduce memory overhead"""

    __slots__ = ("type", "value")

    def __init__(self, type_: TokenType, value: str):
        self.type = type_
        self.value = value

    def __repr__(self) -> str:
        return f"Token({self.type.name}, {self.value!r})"


class ExpressionNode:
    """Base class for expression nodes"""

    pass


class TermNode(ExpressionNode):
    __slots__ = ("value",)

    def __init__(self, value: str):
        self.value = value


class BinaryOpNode(ExpressionNode):
    __slots__ = ("left", "operator", "right")

    def __init__(self, left: ExpressionNode, operator: TokenType, right: ExpressionNode):
        self.left = left
        self.operator = operator
        self.right = right


class UnaryOpNode(ExpressionNode):
    __slots__ = ("operator", "operand")

    def __init__(self, operator: TokenType, operand: ExpressionNode):
        self.operator = operator
        self.operand = operand


class QueryParser:
    TOKEN_PATTERN = re.compile(
        r"(\(|\)|&|\||~)|"  # Operators and parentheses
        r'(#(?:author|title|about):["\'][^"\']*["\'])|'  # #author / #title / #about with quotes
        r'(["\'][^"\']*["\'])|'  # Quoted strings
        r'([^\s\(\)&\|~"\']+)'  # Regular terms
    )

    # Static mappings for faster lookups
    OPERATOR_MAP = {
        "(": (TokenType.LPAREN, "("),
        ")": (TokenType.RPAREN, ")"),
        "&": (TokenType.AND, "&"),
        "|": (TokenType.OR, "|"),
        "~": (TokenType.NOT, "~"),
    }

    def __init__(self) -> None:
        self.tokens: list[QueryToken] = []
        self.pos = 0

    def tokenize(self, query: str) -> list[QueryToken]:
        """Optimized tokenization with single-pass implicit AND insertion"""
        if not query:
            return []

        tokens = []
        prev_token = None

        for match in self.TOKEN_PATTERN.finditer(query):
            token = None

            if match.group(1):  # Operator or parenthesis
                char = match.group(1)
                token_type, value = self.OPERATOR_MAP[char]
                token = QueryToken(token_type, value)
            else:
                # Any other matched group is a term
                value = match.group(0)
                token = QueryToken(TokenType.TERM, value)

            # Insert implicit AND in a single pass
            if prev_token and self._should_insert_and(prev_token, token):
                tokens.append(QueryToken(TokenType.AND, "&"))

            tokens.append(token)
            prev_token = token

        return tokens

    def _should_insert_and(self, prev: QueryToken, curr: QueryToken) -> bool:
        """Check if implicit AND should be inserted between tokens"""
        return (
            (prev.type == TokenType.TERM and curr.type == TokenType.TERM)
            or (prev.type == TokenType.TERM and curr.type == TokenType.LPAREN)
            or (prev.type == TokenType.RPAREN and curr.type == TokenType.TERM)
            or (prev.type in (TokenType.TERM, TokenType.RPAREN) and curr.type == TokenType.NOT)
        )

    def peek(self) -> QueryToken | None:
        """Peek at current token without consuming"""
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def peek_is(self, token_type: TokenType) -> bool:
        """Check whether the current token has the given type"""
        token = self.peek()
        return token is not None and token.type == token_type

    def consume(self) -> QueryToken | None:
        """Consume and return current token"""
        if self.pos < len(self.tokens):
            token = self.tokens[self.pos]
            self.pos += 1
            return token
        return None

    def parse_expression(self, query: str) -> ExpressionNode | None:
        """Parse query string into expression tree"""
        self.tokens = self.tokenize(query)
        self.pos = 0

        if not self.tokens:
            return None

        return self.parse_or()

    def parse_or(self) -> ExpressionNode | None:
        """Parse OR expressions"""
        left = self.parse_and()
        if not left:
            return None

        while self.peek_is(TokenType.OR):
            self.consume()  # consume '|'
            right = self.parse_and()
            if right:
                left = BinaryOpNode(left, TokenType.OR, right)

        return left

    def parse_and(self) -> ExpressionNode | None:
        """Parse AND expressions"""
        left = self.parse_not()
        if not left:
            return None

        while self.peek_is(TokenType.AND):
            self.consume()  # consume '&'
            right = self.parse_not()
            if right:
                left = BinaryOpNode(left, TokenType.AND, right)

        return left

    def parse_not(self) -> ExpressionNode | None:
        """Parse NOT expressions"""
        if self.peek_is(TokenType.NOT):
            self.consume()  # consume '~'
            operand = self.parse_not()  # Allow chaining: ~~term
            if operand:
                return UnaryOpNode(TokenType.NOT, operand)

        return self.parse_primary()

    def parse_primary(self) -> ExpressionNode | None:
        """Parse primary expressions (terms and parenthesized expressions)"""
        token = self.peek()
        if not token:
            return None

        if token.type == TokenType.LPAREN:
            self.consume()  # consume '('
            expr = self.parse_or()
            if self.peek_is(TokenType.RPAREN):
                self.consume()  # consume ')'
            return expr
        if token.type == TokenType.TERM:
            self.consume()
            return TermNode(token.value)

        return None


@lru_cache(maxsize=256)
def parse(query: str) -> ExpressionNode | None:
    """The expression tree of a query without its sort modifiers. A parser holds its place in the query, so each
    parse has its own (searches run in several threads); the tree is shared between callers and never changed."""
    return QueryParser().parse_expression(query)


# (label, search, required list slug) behind the quick-filter chips on the library page.
# A chip that needs a list is hidden while that list does not exist.
QUICK_FILTERS = [
    ("all", "", None),
    ("continue", "#started & ~#sold #by:progress #desc", None),
    ("reading", "@reading & ~#read #by:list", "reading"),
    ("next reads", "@next-reads & #own & ~#read #by:list", "next-reads"),
    ("unread", "#own & ~#read", None),
    ("read", "#read #by:read #desc", None),
    ("to sell", "@sell & #own", "sell"),
]


# (group, label, search, required list slug) in the "more" panel; {year} is the current year.
MORE_FILTERS = [
    ("Reading", "short unread", "#own & ~#read & #pages<250", None),
    ("Reading", "long unread", "#own & ~#read & #pages>500", None),
    ("Reading", "oldest unread", "#own & ~#read #by:bought", None),
    ("Reading", "unread in russian", "#ru & #own & ~#read", None),
    ("Reading", "favourites", "(#4s | #5s) #by:rating #desc", None),
    ("Library", "newest", "#by:bought #desc", None),
    ("Library", "bought {year}", "#bought:{year}", None),
    ("Library", "read {year}", "#read:{year}", None),  # one chip per year with reviews, see more_filters
    ("Library", "reviewed", "#reviewed", None),
    ("Library", "anthologies", "#works", None),
    ("Library", "gifts", "@gifts", "gifts"),
    ("Library", "sold", "#sold", None),
    ("Clean-up", "no isbn", "#missing:isbn", None),
    ("Clean-up", "no year", "#missing:year", None),
    ("Clean-up", "no pages", "#missing:pages", None),
    ("Clean-up", "no language", "#missing:language", None),
    ("Clean-up", "no lists", "#missing:lists", None),
]


# Terms that read someone's reviews or lists: a chip using one is hidden from an account without reading data
READING_TERMS = re.compile(r"#read|#started|#reviewed|#by:progress|#[1-5]s|#by:rating|#missing:lists|@")


def _list_slugs(reader: int | None) -> set[str]:
    from library.models import List as BookList  # noqa: PLC0415 - models imports this module

    return set(BookList.objects.of(reader).values_list("slug", flat=True))


def _shown(query: str, slug: str | None, reader: int | None, slugs: set[str]) -> bool:
    if reader is None and READING_TERMS.search(query):
        return False
    return slug is None or slug in slugs


def quick_filters(reader: int | None) -> list[tuple[str, str]]:
    """The quick-filter chips for `reader` (a user's pk, see `library.access.reader`)."""
    slugs = _list_slugs(reader)
    return [(label, query) for label, query, slug in QUICK_FILTERS if _shown(query, slug, reader, slugs)]


READ_YEAR_CHIPS = 4  # the most recent years with a review; older years can be typed: #read:2014


def _read_years(reader: int | None) -> list[int]:
    from library.models import Review  # noqa: PLC0415 - models imports this module

    years = Review.objects.of(reader).dates("date_read", "year", order="DESC")
    return [d.year for d in years[:READ_YEAR_CHIPS]]


def more_filters(reader: int | None) -> list[tuple[str, list[tuple[str, str]]]]:
    """The "more" panel for `reader` as (group, [(label, search)]), in definition order"""
    slugs = _list_slugs(reader)
    year = date.today().year
    groups: dict[str, list[tuple[str, str]]] = {}
    for group, label, query, slug in MORE_FILTERS:
        if not _shown(query, slug, reader, slugs):
            continue
        chips = groups.setdefault(group, [])
        if query == "#read:{year}":
            chips.extend((f"read {y}", f"#read:{y}") for y in _read_years(reader))
        else:
            chips.append((label.format(year=year), query.format(year=year)))
    return list(groups.items())


def active_more_label(more: list[tuple[str, list[tuple[str, str]]]], search_query: str | None) -> str | None:
    """Label of the "more" chip matching the current search, if any"""
    for _, chips in more:
        for label, query in chips:
            if query == search_query:
                return label
    return None


class BookSearch:
    """
    For example:
      harbour                 - Books with this word (or one starting with it)
      #own & ~#read           - Owned and not read yet
      #author:"Ann Lee"       - Books by this author
      #pages<250 #by:pages    - Short books, the shortest first

    Sort Options:
      #by:read     - Sort by last read date (shows only read books)
      #by:progress - Sort by the day you last read one of its works
      #by:bought   - Sort by purchase date
      #by:cost     - Sort by purchase price
      #by:year     - Sort by publication year
      #by:title    - Sort by title (alphabetical)
      #by:pages    - Sort by number of pages
      #by:rating   - Sort by average rating (shows only rated books)
      #by:sold     - Sort by sale date
      #by:list     - Your own order of the first @list in the search: @next-reads #by:list
      #by:random   - Per-day stable random order (ignores #asc/#desc)
      #by:relevance - Best text match first (the default when the search has plain words)

    Sort Direction: #asc #desc (relevance is always best first, random has none)

    Filters:
      #read        - Books you have read (your own reviews; reading terms are always your own)
      #started     - Books you read some works of, but have not read as a whole
      #reviewed    - Books you wrote a review of
      #own         - Books currently owned (purchased and not sold)
      #sold        - Books that have been sold
      #works       - Books that have works within them
      #en, #ru     - English or russian language books
      #lang:xx     - Books in any language code, e.g. #lang:nl
      #1s ... #5s  - Books ratings
      #missing:X   - Books without isbn, year, pages, language or description; lists: in none of yours
      #id:1,2,3    - Books with these ids (shown on the book page URL)

    Numbers and dates (operators: : = < <= > >=):
      #pages<250       - Shorter than 250 pages (also #pages>500)
      #year>=1950      - First published in or after 1950
      #bought:2026     - Bought in 2026 (YYYY, YYYY-MM or YYYY-MM-DD)
      #bought>2025-06  - Bought after June 2025
      #read:2025       - Read in 2025 (also #sold:2025)

    Text Search (ignores case and accents; plain words match the start of a word):
      pratch         - Words starting with "pratch" in the title, author, works,
                       publisher, ISBN or description
      "the road"     - Quotes: the exact phrase
      #author:"name" - Search by author (use quotes for names with spaces)
      #title:"words" - Search the title only (plain words also match descriptions)

    Meaning (needs an OpenAI key and generated embeddings; best matches first):
      #about:"words" - Books close in meaning, even without the words: #about:"grief at sea"
                       Combine it with filters: #about:"a long journey" #own ~#read

    Lists:
      @list-name   - Books in one of your lists (slugified list name, e.g. @weird-fiction)

    Logical Operators: & | ~

    EXAMPLES:
      python django           - Books containing both "python" AND "django"
      python | javascript     - Books with either "python" OR "javascript"
      #author:"Terry Pratchett" - Books by Terry Pratchett
      @horror & #read         - Read books in the Horror list
      ~@fiction               - Books not in the Fiction list
      #read & #5s             - Read books rated 5 stars
      (#en | #ru) & #own      - Owned books in English or Russian
      #by:rating #desc        - Sort by rating, highest first
      #own & ~#read & #pages<250 - Short books still waiting on the shelf
      #own ~#read #by:bought     - Backlog, oldest purchase first
    """

    # Pre-compiled patterns and static mappings
    SORT_MODIFIERS_PATTERN = re.compile(r"(#by:\w+|#asc|#desc)")
    AUTHOR_PATTERN = re.compile(r"#author:(.+)")
    VALUE_PATTERN = re.compile(r"#\w+:(.+)")
    COMPARISON_PATTERN = re.compile(r"^#(pages|year|bought|read|sold)(<=|>=|<|>|=|:)(.+)$")
    DATE_PATTERN = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")

    NUMBER_FIELDS = {"pages": "number_of_pages", "year": "first_publish_year"}
    DATE_FIELDS = {"bought": "purchase_date", "sold": "sale_date"}
    OPERATOR_LOOKUPS = {
        ":": "exact",
        "=": "exact",
        "<": "lt",
        "<=": "lte",
        ">": "gt",
        ">=": "gte",
    }

    SORT_FIELD_MAP = {
        "#by:read": "latest_read",
        "#by:progress": "progress",
        "#by:bought": "purchase_date",
        "#by:cost": "purchase_price",
        "#by:sold": "sale_date",
        "#by:year": "first_publish_year",
        "#by:title": "title",
        "#by:pages": "number_of_pages",
        "#by:rating": "avg_rating",
        "#by:list": "list",
        "#by:random": "random",
        "#by:relevance": "relevance",
    }

    # bm25 weights in `book_fts` column order: title, author, works, publisher, isbn, description, description_folded
    # (the last two are the same text, so only one counts)
    FTS_WEIGHTS = "10, 6, 4, 2, 2, 1, 0"
    FTS_DESCRIPTION_COLUMN = 5
    LOOKUP_BUCKET = 128
    ISBN_PATTERN = re.compile(r"^[\d-]{10,}$")

    # Cache for frequently used Q objects
    STATIC_FILTERS = {
        "#own": owned_q(),
        "#sold": sold_q(),
        "#works": Q(works_count__gt=0),
        "#en": Q(language_code="en"),
        "#ru": Q(language_code="ru"),
        "#5s": Q(avg_rating=5),
        "#4s": Q(avg_rating__gte=4, avg_rating__lt=5),
        "#3s": Q(avg_rating__gte=3, avg_rating__lt=4),
        "#2s": Q(avg_rating__gte=2, avg_rating__lt=3),
        "#1s": Q(avg_rating__gte=1, avg_rating__lt=2),
    }

    def query(
        self, qs: str | None, semantic: dict[str, dict[int, float]] | None = None, reader: int | None = None
    ) -> tuple[Q, str]:
        """Main query method; `semantic` maps each `#about:` text to its {book id: score} hits (see semantic_terms);
        the reading terms (#read, #reviewed, #read:YYYY, @list, #by:read) are `reader`'s (a user's pk, see
        `library.access.reader`; None has no reading, so they match nothing)"""
        qs = qs or ""
        return self._parse_logical_query(qs, semantic or {}, reader)

    def _parse_logical_query(self, qs: str, semantic: dict[str, dict[int, float]], reader: int | None) -> tuple[Q, str]:
        """Parse and execute logical query"""
        # Extract sorting modifiers first
        order_by, cleaned_qs, additional_filter = self._extract_sorting_modifiers_optimized(qs, reader=reader)

        # Parse the logical expression
        expr = parse(cleaned_qs)
        query = self._evaluate_expression(expr, semantic, reader) if expr else Q()
        # Apply additional filter from sorting modifiers
        if additional_filter:
            query &= additional_filter

        if "#by:" not in qs and (self._text_terms(expr) or self.semantic_ranking_terms(qs)):
            order_by = "relevance"

        return query, order_by

    def text_match(self, qs: str | None) -> str | None:
        """FTS5 query of the search's text terms (those not negated), for ranking and snippets; None without any"""
        _, cleaned_qs, _ = self._extract_sorting_modifiers_optimized(qs or "")
        matches = self._text_terms(parse(cleaned_qs))
        return " OR ".join(matches) or None

    def words(self, qs: str | None) -> str:
        """The words the search asks for, as typed: plain ones, phrases, `#title:` and `#author:`; no filters, lists
        or anything negated."""
        return " ".join(self._words(self._parse_text(qs)))

    def _words(self, node: ExpressionNode | None) -> list[str]:
        if isinstance(node, BinaryOpNode):
            return self._words(node.left) + self._words(node.right)
        if not isinstance(node, TermNode) or not self._fts_term(node.value):
            return []
        if node.value.startswith("#author:"):
            return [self._extract_author_name(node.value) or ""]
        if node.value.startswith("#title:"):
            return [self._extract_value(node.value) or ""]
        return [self._unquote(node.value)]

    def semantic_terms(self, qs: str | None) -> list[str]:
        """The texts of the search's `#about:` terms, negated or not, without repeats, in order.

        All of them need looking up (see `query`): a negated one filters by its hits.
        """
        return list(dict.fromkeys(text for text, _ in self._about_terms(self._parse_text(qs))))

    def semantic_ranking_terms(self, qs: str | None) -> list[str]:
        """The `#about:` texts that rank the results: those not negated"""
        return list(dict.fromkeys(text for text, negated in self._about_terms(self._parse_text(qs)) if not negated))

    def _parse_text(self, qs: str | None) -> ExpressionNode | None:
        _, cleaned_qs, _ = self._extract_sorting_modifiers_optimized(qs or "")
        return parse(cleaned_qs)

    def _about_terms(self, node: ExpressionNode | None, negated: bool = False) -> list[tuple[str, bool]]:
        """(text, under a negation) of each `#about:` term"""
        if isinstance(node, TermNode):
            text = self._extract_value(node.value) if node.value.startswith("#about:") else ""
            return [(text, negated)] if text else []
        if isinstance(node, BinaryOpNode):
            return self._about_terms(node.left, negated) + self._about_terms(node.right, negated)
        if isinstance(node, UnaryOpNode):
            return self._about_terms(node.operand, not negated)
        return []

    def ordering_list(self, qs: str | None) -> str | None:
        """The slug of the list whose order `#by:list` asks for: the search's first `@list` that isn't negated"""
        if "#by:list" not in self.SORT_MODIFIERS_PATTERN.findall(qs or ""):
            return None
        return next(iter(self._list_terms(self._parse_text(qs))), None)

    def _list_terms(self, node: ExpressionNode | None) -> list[str]:
        if isinstance(node, TermNode):
            return [node.value[1:].lower()] if node.value.startswith("@") and len(node.value) > 1 else []
        if isinstance(node, BinaryOpNode):
            return self._list_terms(node.left) + self._list_terms(node.right)
        return []

    def _text_terms(self, node: ExpressionNode | None) -> list[str]:
        if isinstance(node, TermNode):
            match = self._fts_term(node.value)
            return [match] if match else []
        if isinstance(node, BinaryOpNode):
            return self._text_terms(node.left) + self._text_terms(node.right)
        return []  # a negated term says what the book does not match: nothing to rank by

    def _extract_sorting_modifiers_optimized(
        self,
        qs: str,
        default_sort: str = "random",
        reader: int | None = None,
    ) -> tuple[str, str, Q | None]:
        """Optimized extraction of sorting modifiers using regex"""
        sort_field = default_sort
        sort_direction = "asc"
        additional_filter = None

        # Find all modifiers in one pass
        modifiers = []

        def collect(m: re.Match[str]) -> str:
            modifiers.append(m.group(0))
            return ""

        cleaned_qs = self.SORT_MODIFIERS_PATTERN.sub(collect, qs).strip()

        # Process found modifiers
        for modifier in modifiers:
            if modifier.startswith("#by:"):
                sort_field = self.SORT_FIELD_MAP.get(modifier, default_sort)
                if modifier == "#by:read":
                    additional_filter = self._read_by(reader)
                elif modifier == "#by:rating":
                    additional_filter = Q(avg_rating__isnull=False)
            elif modifier in ("#asc", "#desc"):
                sort_direction = modifier[1:]

        order_by = f"-{sort_field}" if sort_direction == "desc" else sort_field
        return order_by, cleaned_qs, additional_filter

    @staticmethod
    @lru_cache(maxsize=256)
    def _extract_author_name(term: str) -> str:
        """Extract and cache author name from #author:{author_name} syntax"""
        match = BookSearch.AUTHOR_PATTERN.match(term)
        if not match:
            return ""

        author_part = match.group(1)

        # Remove quotes if present
        if len(author_part) >= 2 and author_part[0] == author_part[-1] and author_part[0] in ('"', "'"):
            author_part = author_part[1:-1]

        return author_part.strip()

    @staticmethod
    @lru_cache(maxsize=256)
    def _extract_value(term: str) -> str:
        """Value of a `#field:value` term, without quotes"""
        match = BookSearch.VALUE_PATTERN.match(term)
        if not match:
            return ""
        return BookSearch._unquote(match.group(1)).strip()

    def _evaluate_expression(
        self, node: ExpressionNode, semantic: dict[str, dict[int, float]] | None = None, reader: int | None = None
    ) -> Q:
        """Evaluate expression tree into Django Q object"""
        if isinstance(node, TermNode):
            return self._term_to_query(node.value, semantic, reader)
        if isinstance(node, BinaryOpNode):
            left_q = self._evaluate_expression(node.left, semantic, reader)
            right_q = self._evaluate_expression(node.right, semantic, reader)

            if node.operator == TokenType.AND:
                return left_q & right_q
            if node.operator == TokenType.OR:
                return left_q | right_q
        elif isinstance(node, UnaryOpNode) and node.operator == TokenType.NOT:
            return ~self._evaluate_expression(node.operand, semantic, reader)

        return Q()

    @staticmethod
    def _in_list(**list_lookup: Any) -> Q:
        """Books with a list assignment matching the lookup.

        A subquery, not a join: conditions on a multi-valued relation inside
        one filter() bind to a single joined row, so `@a & @b` would require
        one row to be in both lists and never match.
        """
        from library.models import ListAssignment  # noqa: PLC0415 - models imports this module

        return Q(pk__in=ListAssignment.objects.filter(**list_lookup).values("book_id"))

    @staticmethod
    def _read_by(reader: int | None) -> Q:
        """Books `reader` reviewed (none for no reader)."""
        from library.models import Review  # noqa: PLC0415 - models imports this module

        return Q(pk__in=Review.objects.of(reader).values("book_id"))

    @classmethod
    def _started_by(cls, reader: int | None) -> Q:
        """Books `reader` read works of without having read the whole: they are unread too."""
        from library.models import WorkRead  # noqa: PLC0415 - models imports this module

        return Q(pk__in=WorkRead.objects.of(reader).values("work__book_id")) & ~cls._read_by(reader)

    @staticmethod
    def _unquote(value: str) -> str:
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            return value[1:-1]
        return value

    @classmethod
    def _fts_match(cls, text: str, column: str | None = None, prefix: bool = True) -> str | None:
        """FTS5 query for `text` as one quoted phrase (so user input never becomes FTS syntax); None if there is nothing to look for"""
        text = text.strip().replace("ё", "е").replace("Ё", "Е")  # the index folds ё too
        if not any(c.isalnum() for c in text):
            return None
        if cls.ISBN_PATTERN.match(text):
            text = text.replace("-", "")
        match = '"' + text.replace('"', '""') + '"' + ("*" if prefix else "")
        return f"{column} : {match}" if column else match

    def _fts_term(self, term: str) -> str | None:
        """FTS5 query for a text term (plain words, a quoted phrase, #author:, #title:); None for filters and lists"""
        if term.startswith("#author:"):
            return self._fts_match(self._extract_author_name(term), "author")
        if term.startswith("#title:"):
            return self._fts_match(self._extract_value(term), "title")
        if term.startswith("#about:"):
            return None  # by meaning, not by words: see semantic_terms
        if (
            term in self.STATIC_FILTERS
            or term.startswith("@")
            or term in ("#read", "#started")
            or self._special_term_to_query(term) is not None
        ):
            return None
        # a quoted phrase is matched as typed, plain words by prefix
        return self._fts_match(self._unquote(term), prefix=term[0] not in ('"', "'"))

    @staticmethod
    def _fts_q(match: str) -> Q:
        return Q(pk__in=RawSQL("SELECT rowid FROM book_fts WHERE book_fts MATCH %s", [match]))

    @classmethod
    def fts_ranks(cls, match: str) -> dict[int, float]:
        """{book id: bm25 score} of the books matching; a lower score is a better match.

        One query up front: ranking with a subquery per book would run the MATCH again for every row.
        """
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT rowid, bm25(book_fts, {cls.FTS_WEIGHTS}) FROM book_fts WHERE book_fts MATCH %s", [match]
            )
            return dict(cursor.fetchall())

    @classmethod
    def fts_snippets(cls, match: str, book_ids: list[int]) -> dict[int, str]:
        """{book id: description snippet} for those of `book_ids` that match, asked only for the books shown.

        A snippet wraps hits in \\x02 \\x03 and has no markers if only other fields matched.
        """
        if not book_ids:
            return {}
        # `+rowid` keeps the ids from driving the lookup, which would run the MATCH once for each
        sql = (
            f"SELECT rowid, snippet(book_fts, {cls.FTS_DESCRIPTION_COLUMN}, char(2), char(3), '…', 24) "
            f"FROM book_fts WHERE book_fts MATCH %s AND +rowid IN ({', '.join(['%s'] * len(book_ids))})"
        )
        with connection.cursor() as cursor:
            cursor.execute(sql, [match, *book_ids])
            return dict(cursor.fetchall())

    @classmethod
    def lookup_sql(cls, values: dict[int, Any], output_field: Field[Any, Any]) -> RawSQL:
        """The value for each book id from `values`; NULL for books not in it. One JSON parameter, parsed once by SQLite.

        SQLite finds a key by walking an object's keys one by one, so the ids are in buckets: one flat object
        would make each lookup as long as the number of matches.
        """
        buckets: dict[int, dict[int, Any]] = {}
        for book_id, value in values.items():
            buckets.setdefault(book_id // cls.LOOKUP_BUCKET, {})[book_id] = value
        return RawSQL(
            f"json_extract(%s, '$.\"' || (library_book.id / {cls.LOOKUP_BUCKET}) || '\".\"' || library_book.id || '\"')",
            [json.dumps(buckets)],
            output_field=output_field,
        )

    def _term_to_query(
        self, term: str, semantic: dict[str, dict[int, float]] | None = None, reader: int | None = None
    ) -> Q:
        """Convert a single term to a Django Q object"""
        # Check static filters first
        if term in self.STATIC_FILTERS:
            return self.STATIC_FILTERS[term]
        if term == "#read":
            return self._read_by(reader)
        if term == "#started":
            return self._started_by(reader)

        # By meaning: the books the caller found for this text (none if it couldn't)
        if term.startswith("#about:"):
            text = self._extract_value(term)
            return Q(pk__in=list((semantic or {}).get(text, ()))) if text else Q()

        # Text searches: #author:, #title: and plain words
        if term.startswith(("#author:", "#title:")):
            match = self._fts_term(term)
            return self._fts_q(match) if match else Q()

        special = self._special_term_to_query(term, reader)
        if special is not None:
            return special

        # Membership of one of the reader's lists by slug: @list-name
        if term.startswith("@"):
            slug = term[1:].lower()
            if not slug:
                return Q()
            return self._in_list(list__slug=slug, list__user_id=reader) if reader is not None else Q(pk__in=[])

        match = self._fts_term(term)
        return self._fts_q(match) if match else Q()

    @staticmethod
    def _period(value: str) -> tuple[date, date] | None:
        """`YYYY`, `YYYY-MM` or `YYYY-MM-DD` as (first day, day after the last day)"""
        match = BookSearch.DATE_PATTERN.match(value)
        if not match:
            return None
        year = int(match.group(1))
        month = int(match.group(2)) if match.group(2) else None
        day = int(match.group(3)) if match.group(3) else None
        try:
            if month is None:
                return date(year, 1, 1), date(year + 1, 1, 1)
            if day is None:
                end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
                return date(year, month, 1), end
            start = date(year, month, day)
        except ValueError:
            return None
        return start, date.fromordinal(start.toordinal() + 1)

    def _date_q(self, field: str, op: str, value: str) -> Q | None:
        period = self._period(value)
        if period is None:
            return None
        start, end = period
        if op in (":", "="):
            return Q(**{f"{field}__gte": start, f"{field}__lt": end})
        bound = {"<": ("lt", start), "<=": ("lt", end), ">": ("gte", end), ">=": ("gte", start)}[op]
        return Q(**{f"{field}__{bound[0]}": bound[1]})

    def _special_term_to_query(self, term: str, reader: int | None = None) -> Q | None:
        """Terms with a value or a subquery; None when the term is not one of them (or is malformed)"""
        from library.models import Review  # noqa: PLC0415 - models imports this module

        if term == "#reviewed":
            reviewed = Review.objects.of(reader).exclude(review__isnull=True).exclude(review="")
            return Q(pk__in=reviewed.values("book_id"))

        if term.startswith("#id:"):
            ids = [part for part in self._extract_value(term).split(",") if part]
            return Q(pk__in=[int(part) for part in ids]) if ids and all(part.isdigit() for part in ids) else None

        if term.startswith("#lang:"):
            code = self._extract_value(term)
            return Q(language_code__iexact=code) if code else None

        if term == "#missing:lists":
            return ~self._in_list(list__user_id=reader) if reader is not None else Q(pk__in=[])

        if term.startswith("#missing:"):
            missing = {
                "isbn": Q(isbn__isnull=True) | Q(isbn=""),
                "year": Q(first_publish_year__isnull=True),
                "pages": Q(number_of_pages__isnull=True),
                "language": Q(language_code__isnull=True) | Q(language_code=""),
                "description": Q(description__isnull=True) | Q(description=""),
            }
            return missing.get(self._extract_value(term))

        match = self.COMPARISON_PATTERN.match(term)
        if not match:
            return None
        name, op, value = match.groups()
        if name in self.NUMBER_FIELDS:
            if not value.isdigit():
                return None
            return Q(**{f"{self.NUMBER_FIELDS[name]}__{self.OPERATOR_LOOKUPS[op]}": int(value)})
        if name in self.DATE_FIELDS:
            return self._date_q(self.DATE_FIELDS[name], op, value)
        # #read:2025 - a review dated in the period (a book can have several)
        in_period = self._date_q("date_read", op, value)
        if in_period is None:
            return None
        return Q(pk__in=Review.objects.of(reader).filter(in_period).values("book_id"))
