"""
Table-driven tests for query parser functionality
Tests different query types by asserting exact Q expression output
"""

from django.db.models import Q
from django.test import TestCase

from herodotus.datetime_ext import HistoricalDateTime
from herodotus.query_parser import parse_query


class LarkQueryParserTableTests(TestCase):
    """Table-driven tests for the Lark-based query parser"""

    def test_lark_parser_basic_functionality(self) -> None:
        """Test basic Lark parser functionality matches expected Q objects"""
        test_cases = [
            # Basic searches
            ("writer", Q(title__icontains="writer") | Q(description__icontains="writer")),
            ('"ancient rome"', Q(title__icontains="ancient rome") | Q(description__icontains="ancient rome")),
            # Field searches
            ('title:"julius caesar"', Q(title__icontains="julius caesar")),
            ('description:"roman general"', Q(description__icontains="roman general")),
            # Date queries
            ("after 2020", Q(start_timestamp__gt=3541271039)),
            ("before 1066", Q(start_timestamp__lt=3038988960)),
            # Logical operations
            (
                "writer AND poet",
                (Q(title__icontains="writer") | Q(description__icontains="writer"))
                & (Q(title__icontains="poet") | Q(description__icontains="poet")),
            ),
            (
                "writer OR battle",
                (Q(title__icontains="writer") | Q(description__icontains="writer"))
                | (Q(title__icontains="battle") | Q(description__icontains="battle")),
            ),
            ("NOT war", ~(Q(title__icontains="war") | Q(description__icontains="war"))),
            # Complex expressions
            (
                '(writer OR poet) AND title:"caesar"',
                (
                    (Q(title__icontains="writer") | Q(description__icontains="writer"))
                    | (Q(title__icontains="poet") | Q(description__icontains="poet"))
                )
                & Q(title__icontains="caesar"),
            ),
        ]

        for query_string, expected_q in test_cases:
            with self.subTest(query=query_string):
                result_q = parse_query(query_string)
                self.assertEqual(str(result_q), str(expected_q))

    def test_lark_standalone_date_queries(self) -> None:
        """Test Lark parser handles standalone date queries correctly"""
        test_cases = [
            # Standalone year should create date range query
            (
                "2020",
                (
                    (
                        Q(event_type="continuous")
                        & Q(end_timestamp__gte=HistoricalDateTime(2020, 1, 1).key)
                        & Q(start_timestamp__lte=HistoricalDateTime(2020, 12, 31, 23, 59).key)
                    )
                    | (
                        Q(event_type="instant")
                        & Q(start_timestamp__gte=HistoricalDateTime(2020, 1, 1).key)
                        & Q(start_timestamp__lte=HistoricalDateTime(2020, 12, 31, 23, 59).key)
                    )
                ),
            ),
            # Negative year
            (
                "-400",
                (
                    (Q(event_type="continuous") & Q(end_timestamp__gte=2267946720) & Q(start_timestamp__lte=2267991359))
                    | (
                        Q(event_type="instant")
                        & Q(start_timestamp__gte=2267946720)
                        & Q(start_timestamp__lte=2267991359)
                    )
                ),
            ),
            # Year-month
            (
                "2020-06",
                (
                    (Q(event_type="continuous") & Q(end_timestamp__gte=3540962880) & Q(start_timestamp__lte=3541006079))
                    | (
                        Q(event_type="instant")
                        & Q(start_timestamp__gte=3540962880)
                        & Q(start_timestamp__lte=3541006079)
                    )
                ),
            ),
        ]

        for query_string, expected_q in test_cases:
            with self.subTest(query=query_string):
                result_q = parse_query(query_string)
                self.assertEqual(str(result_q), str(expected_q))

    def test_lark_between_date_queries(self) -> None:
        """Test Lark parser handles between date queries correctly"""
        test_cases = [
            (
                "between 1000 and 1500",
                (
                    (
                        Q(event_type="continuous")
                        & Q(end_timestamp__gte=HistoricalDateTime(1000, 1, 1).key)
                        & Q(start_timestamp__lte=HistoricalDateTime(1500, 1, 1).key)
                    )
                    | (
                        Q(event_type="instant")
                        & Q(start_timestamp__gte=HistoricalDateTime(1000, 1, 1).key)
                        & Q(start_timestamp__lte=HistoricalDateTime(1500, 1, 1).key)
                    )
                ),
            ),
            (
                "between -500 and -400",
                (
                    (
                        Q(event_type="continuous")
                        & Q(end_timestamp__gte=HistoricalDateTime(-500, 1, 1).key)
                        & Q(start_timestamp__lte=HistoricalDateTime(-400, 1, 1).key)
                    )
                    | (
                        Q(event_type="instant")
                        & Q(start_timestamp__gte=HistoricalDateTime(-500, 1, 1).key)
                        & Q(start_timestamp__lte=HistoricalDateTime(-400, 1, 1).key)
                    )
                ),
            ),
        ]

        for query_string, expected_q in test_cases:
            with self.subTest(query=query_string):
                result_q = parse_query(query_string)
                self.assertEqual(str(result_q), str(expected_q))
