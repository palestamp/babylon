import logging
import re
from typing import List, Optional, Tuple
from enum import Enum
from functools import lru_cache

from django.db.models import Q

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

    def __repr__(self):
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

    def __init__(
        self, left: ExpressionNode, operator: TokenType, right: ExpressionNode
    ):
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
        r'(#author:["\'][^"\']*["\'])|'  # #author with quotes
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

    def __init__(self):
        self.tokens: List[QueryToken] = []
        self.pos = 0

    def tokenize(self, query: str) -> List[QueryToken]:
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
        )

    def peek(self) -> Optional[QueryToken]:
        """Peek at current token without consuming"""
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def peek_is(self, token_type: TokenType) -> bool:
        """Check whether the current token has the given type"""
        token = self.peek()
        return token is not None and token.type == token_type

    def consume(self) -> Optional[QueryToken]:
        """Consume and return current token"""
        if self.pos < len(self.tokens):
            token = self.tokens[self.pos]
            self.pos += 1
            return token
        return None

    def parse_expression(self, query: str) -> Optional[ExpressionNode]:
        """Parse query string into expression tree"""
        self.tokens = self.tokenize(query)
        self.pos = 0

        if not self.tokens:
            return None

        return self.parse_or()

    def parse_or(self) -> Optional[ExpressionNode]:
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

    def parse_and(self) -> Optional[ExpressionNode]:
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

    def parse_not(self) -> Optional[ExpressionNode]:
        """Parse NOT expressions"""
        if self.peek_is(TokenType.NOT):
            self.consume()  # consume '~'
            operand = self.parse_not()  # Allow chaining: ~~term
            if operand:
                return UnaryOpNode(TokenType.NOT, operand)

        return self.parse_primary()

    def parse_primary(self) -> Optional[ExpressionNode]:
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
        elif token.type == TokenType.TERM:
            self.consume()
            return TermNode(token.value)

        return None


# (label, search) pairs behind the quick-filter chips on the library page
QUICK_FILTERS = [
    ("all", ""),
    ("owned", "#own"),
    ("unread", "#own & ~#read"),
    ("read", "#read"),
    ("sold", "#sold"),
]


class BookSearch:
    """
    Sort Options:
      #by:read     - Sort by last read date (shows only read books)
      #by:bought   - Sort by purchase date
      #by:cost     - Sort by purchase price
      #by:year     - Sort by publication year
      #by:title    - Sort by title (alphabetical)
      #by:pages    - Sort by number of pages
      #by:rating   - Sort by average rating (shows only rated books)
      #by:random   - Per-day stable random order (ignores #asc/#desc)

    Sort Direction: #asc #desc

    Filters:
      #read        - Books that have been read
      #own         - Books currently owned (purchased and not sold)
      #sold        - Books that have been sold
      #works       - Books that have works within them
      #en, #ru     - English or russian language books
      #1s ... #5s  - Books ratings

    Author Search:
      #author:"name" - Search by author (use quotes for names with spaces)

    Lists:
      @list-name   - Books in a list (slugified list name, e.g. @weird-fiction)
                     Plain words also match list names.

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
    """

    # Pre-compiled patterns and static mappings
    SORT_MODIFIERS_PATTERN = re.compile(r"(#by:\w+|#asc|#desc)")
    AUTHOR_PATTERN = re.compile(r"#author:(.+)")

    SORT_FIELD_MAP = {
        "#by:read": "latest_read",
        "#by:bought": "purchase_date",
        "#by:cost": "purchase_price",
        "#by:sold": "sale_date",
        "#by:year": "first_publish_year",
        "#by:title": "title",
        "#by:pages": "number_of_pages",
        "#by:rating": "avg_rating",
        "#by:random": "random",
    }

    # Cache for frequently used Q objects
    STATIC_FILTERS = {
        "#read": Q(reviews__isnull=False),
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

    def __init__(self):
        self.parser = QueryParser()

    def query(self, qs):
        """Main query method"""
        qs = qs or ""
        return self._parse_logical_query(qs)

    def _parse_logical_query(self, qs: str):
        """Parse and execute logical query"""
        # Extract sorting modifiers first
        order_by, cleaned_qs, additional_filter = (
            self._extract_sorting_modifiers_optimized(qs)
        )

        # Parse the logical expression
        expr = self.parser.parse_expression(cleaned_qs)
        query = self._evaluate_expression(expr) if expr else Q()
        # Apply additional filter from sorting modifiers
        if additional_filter:
            query &= additional_filter

        return query, order_by

    def _extract_sorting_modifiers_optimized(
        self, qs: str, default_sort="random",
    ) -> Tuple[str, str, Optional[Q]]:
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
                    additional_filter = Q(reviews__isnull=False)
                elif modifier == "#by:rating":
                    additional_filter = Q(avg_rating__isnull=False)
            elif modifier in ("#asc", "#desc"):
                sort_direction = modifier[1:]
        
        order_by = (
            f"-{sort_field}"
            if sort_direction == "desc"
            else sort_field
        )
        return order_by, cleaned_qs, additional_filter

    @lru_cache(maxsize=256)
    def _extract_author_name(self, term: str) -> str:
        """Extract and cache author name from #author:{author_name} syntax"""
        match = self.AUTHOR_PATTERN.match(term)
        if not match:
            return ""

        author_part = match.group(1)

        # Remove quotes if present
        if (
            len(author_part) >= 2
            and author_part[0] == author_part[-1]
            and author_part[0] in ('"', "'")
        ):
            author_part = author_part[1:-1]

        return author_part.strip()

    def _evaluate_expression(self, node: ExpressionNode) -> Q:
        """Evaluate expression tree into Django Q object"""
        if isinstance(node, TermNode):
            return self._term_to_query(node.value)
        elif isinstance(node, BinaryOpNode):
            left_q = self._evaluate_expression(node.left)
            right_q = self._evaluate_expression(node.right)

            if node.operator == TokenType.AND:
                return left_q & right_q
            elif node.operator == TokenType.OR:
                return left_q | right_q
        elif isinstance(node, UnaryOpNode):
            if node.operator == TokenType.NOT:
                return ~self._evaluate_expression(node.operand)

        return Q()

    @staticmethod
    def _in_list(**list_lookup) -> Q:
        """Books with a list assignment matching the lookup.

        A subquery, not a join: conditions on a multi-valued relation inside
        one filter() bind to a single joined row, so `@a & @b` would require
        one row to be in both lists and never match.
        """
        from library.models import ListAssignment  # models imports this module

        return Q(pk__in=ListAssignment.objects.filter(**list_lookup).values("book_id"))

    def _term_to_query(self, term: str) -> Q:
        """Convert a single term to a Django Q object"""
        # Check static filters first
        if term in self.STATIC_FILTERS:
            return self.STATIC_FILTERS[term]

        # Handle author searches
        if term.startswith("#author:"):
            author_name = self._extract_author_name(term)
            return Q(author__icontains=author_name) if author_name else Q()

        # List membership by slug: @list-name
        if term.startswith("@"):
            slug = term[1:].lower()
            return self._in_list(list__slug=slug) if slug else Q()

        # Regular text search
        return (
            Q(title__icontains=term)
            | Q(description__icontains=term)
            | Q(author__icontains=term)
            | self._in_list(list__name__icontains=term)
        )
