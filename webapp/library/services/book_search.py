import logging
import re
from typing import List, Optional

from django.db.models import Q, Avg

from ..models import Book


logger = logging.getLogger(__name__)


class QueryToken:
    def __init__(self, type_: str, value: str):
        self.type = type_
        self.value = value

    def __repr__(self):
        return f"Token({self.type}, {self.value!r})"


class ExpressionNode:
    pass


class TermNode(ExpressionNode):
    def __init__(self, token: QueryToken):
        self.token = token


class BinaryOpNode(ExpressionNode):
    def __init__(self, left: ExpressionNode, operator: str, right: ExpressionNode):
        self.left = left
        self.operator = operator
        self.right = right


class UnaryOpNode(ExpressionNode):
    def __init__(self, operator: str, operand: ExpressionNode):
        self.operator = operator
        self.operand = operand


class QueryParser:
    def __init__(self):
        self.tokens: List[QueryToken] = []
        self.pos = 0

    def tokenize(self, query: str) -> List[QueryToken]:
        # Pattern to match: operators/parentheses, author with quoted string, quoted strings, or regular terms
        pattern = r'(\(|\)|&|\||~)|(#author:"[^"]*")|(#author:\'[^\']*\')|("[^"]*")|(\'[^\']*\')|([^\s\(\)&\|~"\']+)'
        tokens = []

        for match in re.finditer(pattern, query):
            if match.group(1):  # Operator or parenthesis
                char = match.group(1)
                if char in "()":
                    tokens.append(QueryToken("PAREN", char))
                elif char == "&":
                    tokens.append(QueryToken("AND", char))
                elif char == "|":
                    tokens.append(QueryToken("OR", char))
                elif char == "~":
                    tokens.append(QueryToken("NOT", char))
            elif match.group(2):  # #author with double quotes
                tokens.append(QueryToken("TERM", match.group(2)))
            elif match.group(3):  # #author with single quotes
                tokens.append(QueryToken("TERM", match.group(3)))
            elif match.group(4):  # Double-quoted string
                tokens.append(QueryToken("TERM", match.group(4)))
            elif match.group(5):  # Single-quoted string
                tokens.append(QueryToken("TERM", match.group(5)))
            elif match.group(6):  # Regular term
                tokens.append(QueryToken("TERM", match.group(6)))

        # Insert implicit AND tokens between consecutive terms
        return self._insert_implicit_and(tokens)

    def _insert_implicit_and(self, tokens: List[QueryToken]) -> List[QueryToken]:
        """Insert implicit AND tokens between consecutive terms that aren't separated by operators."""
        if len(tokens) <= 1:
            return tokens

        result = []
        for i, token in enumerate(tokens):
            result.append(token)

            # Check if we should insert an implicit AND
            if i < len(tokens) - 1:
                current = token
                next_token = tokens[i + 1]

                # Insert AND between: TERM->TERM, TERM->PAREN(, PAREN)->TERM
                should_insert = (
                    (current.type == "TERM" and next_token.type == "TERM")
                    or (
                        current.type == "TERM"
                        and next_token.type == "PAREN"
                        and next_token.value == "("
                    )
                    or (
                        current.type == "PAREN"
                        and current.value == ")"
                        and next_token.type == "TERM"
                    )
                )

                if should_insert:
                    result.append(QueryToken("AND", "&"))

        return result

    def peek(self) -> Optional[QueryToken]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def consume(self) -> Optional[QueryToken]:
        token = self.peek()
        if token:
            self.pos += 1
        return token

    def parse_expression(self, query: str) -> Optional[ExpressionNode]:
        self.tokens = self.tokenize(query)
        self.pos = 0

        if not self.tokens:
            return None

        return self.parse_or()

    def parse_or(self) -> Optional[ExpressionNode]:
        left = self.parse_and()
        if not left:
            return None

        while True:
            token = self.peek()
            if not token or token.type != "OR":
                break
            self.consume()  # consume '|'
            right = self.parse_and()
            if right:
                left = BinaryOpNode(left, "OR", right)

        return left

    def parse_and(self) -> Optional[ExpressionNode]:
        left = self.parse_not()
        if not left:
            return None

        while True:
            token = self.peek()
            if not token or token.type != "AND":
                break
            self.consume()  # consume '&'
            right = self.parse_not()
            if right:
                left = BinaryOpNode(left, "AND", right)

        return left

    def parse_not(self) -> Optional[ExpressionNode]:
        token = self.peek()
        if token and token.type == "NOT":
            self.consume()  # consume '~'
            operand = self.parse_not()  # Allow chaining: ~~term
            if operand:
                return UnaryOpNode("NOT", operand)

        return self.parse_primary()

    def parse_primary(self) -> Optional[ExpressionNode]:
        token = self.peek()
        if not token:
            return None

        if token.type == "PAREN" and token.value == "(":
            self.consume()  # consume '('
            expr = self.parse_or()
            next_token = self.peek()
            if next_token and next_token.type == "PAREN" and next_token.value == ")":
                self.consume()  # consume ')'
            return expr
        elif token.type == "TERM":
            self.consume()
            return TermNode(token)

        return None


class BookSearch:
    def __init__(self):
        self.parser = QueryParser()

    def query(self, qs):
        qs = qs or ""
        query = self._parse_logical_query(qs)
        return query

    def _parse_logical_query(self, qs: str):
        # Extract sorting modifiers first
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self._extract_sorting_modifiers(qs)
        )

        # Parse the logical expression
        expr = self.parser.parse_expression(cleaned_qs)
        if not expr:
            query = Q()
        else:
            query = self._evaluate_expression(expr)

        # Apply additional filter from sorting modifiers (e.g., #by:read requires read books)
        if additional_filter:
            query &= additional_filter

        # Apply sorting
        order_by = self._get_order_by(sort_field, sort_direction)

        # Build base queryset
        queryset = Book.objects.annotate(avg_rating=Avg("reviews__rating")).filter(
            query
        )

        out = queryset.order_by(order_by).distinct()
        return out

    def _extract_sorting_modifiers(self, qs: str):
        # Extract sorting modifiers from query string
        sort_field = None
        sort_direction = "desc"
        additional_filter = None

        # Remove sorting modifiers and return cleaned query
        parts = qs.split()
        cleaned_parts = []

        for part in parts:
            if part.startswith("#by:"):
                field_map = {
                    "#by:read": "reviews__date_read",
                    "#by:bought": "purchase_date",
                    "#by:cost": "purchase_price",
                    "#by:year": "first_publish_year",
                    "#by:title": "title",
                    "#by:pages": "number_of_pages",
                    "#by:rating": "avg_rating",
                }
                sort_field = field_map.get(part)

                # Apply additional filter for #by:read
                if part == "#by:read":
                    additional_filter = Q(reviews__isnull=False)
                elif part == "#by:rating":
                    additional_filter = Q(avg_rating__isnull=False)

            elif part in ["#asc", "#desc"]:
                sort_direction = part[1:]  # Remove #
            else:
                cleaned_parts.append(part)

        return sort_field, sort_direction, " ".join(cleaned_parts), additional_filter

    def _get_order_by(self, sort_field: Optional[str], sort_direction: str) -> str:
        if not sort_field:
            return "title"

        if sort_direction == "asc":
            return sort_field
        else:
            return f"-{sort_field}"

    def _evaluate_expression(self, node: ExpressionNode) -> Q:
        if isinstance(node, TermNode):
            return self._term_to_query(node.token.value)
        elif isinstance(node, BinaryOpNode):
            left_q = self._evaluate_expression(node.left)
            right_q = self._evaluate_expression(node.right)

            if node.operator == "AND":
                return left_q & right_q
            elif node.operator == "OR":
                return left_q | right_q
        elif isinstance(node, UnaryOpNode):
            operand_q = self._evaluate_expression(node.operand)

            if node.operator == "NOT":
                return ~operand_q

        return Q()

    def _extract_author_name(self, term: str) -> str:
        # Extract author name from #author:{author_name} syntax
        # Handle both quoted and unquoted author names
        author_match = re.match(r"""#author:(.+)""", term)
        if not author_match:
            return ""

        author_part = author_match.group(1)

        print(author_part)
        # Remove surrounding quotes if present
        if (author_part.startswith('"') and author_part.endswith('"')) or (
            author_part.startswith("'") and author_part.endswith("'")
        ):
            author_part = author_part[1:-1]

        return author_part.strip()

    def _term_to_query(self, term: str) -> Q:
        # Convert a single term to a Django Q object
        if term == "#read":
            return Q(reviews__isnull=False)
        elif term == "#own":
            return Q(purchase_date__isnull=False)
        elif term == "#en":
            return Q(language_code="en")
        elif term == "#ru":
            return Q(language_code="ru")
        elif term == "#5s":
            return Q(avg_rating__gte=5, avg_rating__lte=5)
        elif term == "#4s":
            return Q(avg_rating__gte=4, avg_rating__lt=5)
        elif term == "#3s":
            return Q(avg_rating__gte=3, avg_rating__lt=4)
        elif term == "#2s":
            return Q(avg_rating__gte=2, avg_rating__lt=3)
        elif term == "#1s":
            return Q(avg_rating__gte=1, avg_rating__lt=2)
        elif term.startswith("#author:"):
            # Author-specific search: #author:{author_name}
            author_name = self._extract_author_name(term)
            if author_name:
                return Q(author__icontains=author_name)
            return Q()  # Return empty query if no valid author name
        else:
            # Regular text search (includes books containing this text)
            return (
                Q(title__icontains=term)
                | Q(description__icontains=term)
                | Q(author__icontains=term)
            )
