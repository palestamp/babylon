"""The search language of events (words, quoted text, title:"...", dates, after/before/between, and/or/not), parsed
with Lark into a Django Q object."""

import calendar
import logging
import re
from typing import cast

from django.db.models import Q
from lark import Lark, Token, Transformer, v_args

from .datetime_ext import HistoricalDateTime

logger = logging.getLogger(__name__)


def parse_flexible_datetime(date_str: str) -> HistoricalDateTime:
    """Parse flexible datetime formats - reused from original implementation."""
    date_str = date_str.strip()

    # Pattern for YYYY
    year_pattern = r"^([+-]?\d{1,})$"
    # Pattern for YYYY-MM
    year_month_pattern = r"^([+-]?\d{1,})-(\d{1,2})$"
    # Pattern for YYYY-MM-DD
    year_month_day_pattern = r"^([+-]?\d{1,})-(\d{1,2})-(\d{1,2})$"
    # Pattern for YYYY-MM-DD HH:MM
    full_pattern = r"^([+-]?\d{1,})-(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{1,2})$"

    # Try full datetime format first
    match = re.match(full_pattern, date_str)
    if match:
        year, month, day, hour, minute = match.groups()
        return HistoricalDateTime(int(year), int(month), int(day), int(hour), int(minute))

    # Try date only format
    match = re.match(year_month_day_pattern, date_str)
    if match:
        year, month, day = match.groups()
        return HistoricalDateTime(int(year), int(month), int(day))

    # Try year-month format
    match = re.match(year_month_pattern, date_str)
    if match:
        year, month = match.groups()
        return HistoricalDateTime(int(year), int(month), 1)

    # Try year only format
    match = re.match(year_pattern, date_str)
    if match:
        year = match.groups()[0]
        return HistoricalDateTime(int(year), 1, 1)

    raise ValueError(f"Invalid datetime format: {date_str}")


# Fixed grammar with proper terminal definitions and priorities
QUERY_GRAMMAR = r"""
start: expression

?expression: or_expression

or_expression: and_expression ("or"i and_expression)*
and_expression: not_expression ("and"i not_expression)*
not_expression: NOT primary
              | primary

?primary: "(" expression ")"
        | field_query
        | date_query
        | standalone_date
        | text_query

// Field queries - field name followed by colon and quoted string
field_query: FIELD_NAME ":" QUOTED_STRING

// Date queries with keywords - separate rules for each type
date_query: between_query
          | after_query
          | before_query

between_query: "between"i DATETIME "and"i DATETIME
after_query: "after"i DATETIME
before_query: "before"i DATETIME

// Text queries for everything else
text_query: QUOTED_STRING
          | WORD

// Standalone date query - when a date/year is given alone, query events from that period
standalone_date: DATETIME

// Terminals with explicit priorities (higher number = higher priority)
// Field names get highest priority to match before WORD
FIELD_NAME.10: "title"i | "description"i

// Keywords get high priority to avoid conflicts with WORD
BETWEEN.9: "between"i
AFTER.9: "after"i
BEFORE.9: "before"i
AND.9: "and"i
OR.9: "or"i
NOT.9: "not"i

// DateTime patterns - medium priority
DATETIME.5: SIGNED_NUMBER ("-" NUMBER ("-" NUMBER (" " NUMBER ":" NUMBER)?)?)?

// Quoted strings - medium priority
QUOTED_STRING.4: "\"" /([^"\\\\]|\\\\.|\\\\\\\\|\\\\")*/  "\""

// Words get lowest priority to be matched last
WORD.1: /[#a-zA-Z0-9_-]+/

// Number components
SIGNED_NUMBER: ["+"|"-"] NUMBER
NUMBER: /\d+/

// Whitespace handling
%import common.WS
%ignore WS
"""


@v_args(inline=True)
class QueryTransformer(Transformer[Q, Q]):
    """Transform parse tree into Django Q objects using proper v_args decoration."""

    def start(self, expr: Q) -> Q:
        """Handle start rule."""
        return expr

    def or_expression(self, first: Q, *rest: Q) -> Q:
        """Handle OR expressions."""
        result = first
        for item in rest:
            result = result | item
        return result

    def and_expression(self, first: Q, *rest: Q) -> Q:
        """Handle AND expressions."""
        result = first
        for item in rest:
            result = result & item
        return result

    def not_expression(self, *args: Q) -> Q:
        """Handle NOT expressions."""
        if len(args) == 1:
            # No NOT operator, just return the expression
            return args[0]
        # NOT operator present, return negated expression (args[0] is NOT token, args[1] is expression)
        return ~args[1]

    def field_query(self, field_name: str, quoted_string: str) -> Q:
        """Handle field:"text" queries."""
        text = self._unquote_string(str(quoted_string))
        if str(field_name).lower() == "title":
            return Q(title__icontains=text)
        return Q(description__icontains=text)  # FIELD_NAME knows no other

    def date_query(self, query: Q) -> Q:
        """Handle date queries - dispatch to specific type."""
        return query

    def between_query(self, start_datetime: str, end_datetime: str) -> Q:
        """Handle between X and Y date searches."""
        start_datetime_str = str(start_datetime)
        end_datetime_str = str(end_datetime)

        try:
            start_date = parse_flexible_datetime(start_datetime_str)
            end_date = parse_flexible_datetime(end_datetime_str)

            # Events overlap if they intersect with the date range
            return (
                Q(event_type="continuous") & Q(end_timestamp__gte=start_date.key) & Q(start_timestamp__lte=end_date.key)
            ) | (
                Q(event_type="instant") & Q(start_timestamp__gte=start_date.key) & Q(start_timestamp__lte=end_date.key)
            )
        except ValueError:
            return Q(pk__isnull=True)

    def after_query(self, datetime: str) -> Q:
        """Handle after X date searches."""
        datetime_str = str(datetime)

        try:
            date = parse_flexible_datetime(datetime_str)

            # For after queries, extend to end of period if needed
            if "-" not in datetime_str:  # Just year
                date = HistoricalDateTime(date.y, 12, 31, 23, 59)
            elif datetime_str.count("-") == 1:  # Year-month
                last_day = calendar.monthrange(date.y, date.m)[1]
                date = HistoricalDateTime(date.y, date.m, last_day, 23, 59)
            elif " " not in datetime_str:  # Just date, no time
                date = HistoricalDateTime(date.y, date.m, date.d, 23, 59)

            return Q(start_timestamp__gt=date.key)
        except ValueError:
            return Q(pk__isnull=True)

    def before_query(self, datetime: str) -> Q:
        """Handle before X date searches."""
        datetime_str = str(datetime)

        try:
            date = parse_flexible_datetime(datetime_str)
            return Q(start_timestamp__lt=date.key)
        except ValueError:
            return Q(pk__isnull=True)

    def text_query(self, text: str) -> Q:
        """Handle text queries (quoted strings, words, standalone datetimes)."""
        if isinstance(text, Token):
            content = self._unquote_string(str(text)) if text.type == "QUOTED_STRING" else str(text)
        else:
            content = str(text)

        return Q(title__icontains=content) | Q(description__icontains=content)

    def standalone_date(self, datetime: str) -> Q:
        """Handle standalone date queries - query events from that time period."""
        datetime_str = str(datetime)

        try:
            date = parse_flexible_datetime(datetime_str)

            # For standalone date queries, find events that overlap with the time period
            if "-" not in datetime_str:  # Just year (e.g., "2020")
                start_date = HistoricalDateTime(date.y, 1, 1)
                end_date = HistoricalDateTime(date.y, 12, 31, 23, 59)
            elif datetime_str.count("-") == 1:  # Year-month (e.g., "2020-06")
                last_day = calendar.monthrange(date.y, date.m)[1]
                start_date = HistoricalDateTime(date.y, date.m, 1)
                end_date = HistoricalDateTime(date.y, date.m, last_day, 23, 59)
            elif " " not in datetime_str:  # Full date (e.g., "2020-06-15")
                start_date = HistoricalDateTime(date.y, date.m, date.d)
                end_date = HistoricalDateTime(date.y, date.m, date.d, 23, 59)
            else:  # Full datetime (e.g., "2020-06-15 14:30")
                # For exact datetime, find events that include this moment
                return (
                    Q(event_type="continuous") & Q(start_timestamp__lte=date.key) & Q(end_timestamp__gte=date.key)
                ) | (Q(event_type="instant") & Q(start_timestamp=date.key))

            # Events overlap if they intersect with the date range
            return (
                Q(event_type="continuous") & Q(end_timestamp__gte=start_date.key) & Q(start_timestamp__lte=end_date.key)
            ) | (
                Q(event_type="instant") & Q(start_timestamp__gte=start_date.key) & Q(start_timestamp__lte=end_date.key)
            )
        except ValueError:
            # If date parsing fails, fall back to text search
            return Q(title__icontains=datetime_str) | Q(description__icontains=datetime_str)

    def _unquote_string(self, quoted_str: str) -> str:
        """Remove quotes and handle escape sequences."""
        if quoted_str.startswith('"') and quoted_str.endswith('"'):
            content = quoted_str[1:-1]
            # Handle escape sequences
            content = content.replace('\\"', '"')
            return content.replace("\\\\", "\\")
        return quoted_str


class LarkQueryParser:
    """Main parser class using Lark generator with fixed implementation."""

    def __init__(self) -> None:
        self.parser = Lark(QUERY_GRAMMAR, parser="lalr", transformer=QueryTransformer())

    def parse(self, query_string: str) -> Q:
        """Parse a query string and return a Django Q object."""
        if not query_string or not query_string.strip():
            return Q()

        try:
            return cast(Q, self.parser.parse(query_string.strip()))
        except Exception as e:
            # Graceful degradation - return empty query on any parsing error
            logger.warning("could not parse the search %r: %s", query_string, e)
            return Q()


# Global parser instance
_parser = LarkQueryParser()


def parse_query(query_string: str) -> Q:
    """Parse a query string using the fixed Lark parser."""
    return _parser.parse(query_string)
