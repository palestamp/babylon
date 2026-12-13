from datetime import date

from django.db.models import Q
from django.test import TestCase

from library.services.book_search import (
    BinaryOpNode,
    BookSearch,
    QueryParser,
    QueryToken,
    TermNode,
    TokenType,
    UnaryOpNode,
)
from library.tests.factories import owner


class TestQueryToken(TestCase):
    def test_token_creation(self):
        token = QueryToken(TokenType.TERM, "django")
        self.assertEqual(token.type, TokenType.TERM)
        self.assertEqual(token.value, "django")

    def test_token_repr(self):
        token = QueryToken(TokenType.AND, "&")
        self.assertEqual(repr(token), "Token(AND, '&')")


class TestQueryParser(TestCase):
    def setUp(self):
        self.parser = QueryParser()

    def test_tokenize_simple_term(self):
        tokens = self.parser.tokenize("django")
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0].type, TokenType.TERM)
        self.assertEqual(tokens[0].value, "django")

    def test_tokenize_multiple_terms(self):
        tokens = self.parser.tokenize("django python")
        self.assertEqual(len(tokens), 3)  # django, &, python
        self.assertEqual(tokens[0].type, TokenType.TERM)
        self.assertEqual(tokens[0].value, "django")
        self.assertEqual(tokens[1].type, TokenType.AND)
        self.assertEqual(tokens[1].value, "&")
        self.assertEqual(tokens[2].type, TokenType.TERM)
        self.assertEqual(tokens[2].value, "python")

    def test_tokenize_with_operators(self):
        tokens = self.parser.tokenize("django & python")
        self.assertEqual(len(tokens), 3)
        self.assertEqual(tokens[0].type, TokenType.TERM)
        self.assertEqual(tokens[0].value, "django")
        self.assertEqual(tokens[1].type, TokenType.AND)
        self.assertEqual(tokens[1].value, "&")
        self.assertEqual(tokens[2].type, TokenType.TERM)
        self.assertEqual(tokens[2].value, "python")

    def test_tokenize_with_parentheses(self):
        tokens = self.parser.tokenize("(django | python)")
        self.assertEqual(len(tokens), 5)
        self.assertEqual(tokens[0].type, TokenType.LPAREN)
        self.assertEqual(tokens[0].value, "(")
        self.assertEqual(tokens[1].type, TokenType.TERM)
        self.assertEqual(tokens[1].value, "django")
        self.assertEqual(tokens[2].type, TokenType.OR)
        self.assertEqual(tokens[2].value, "|")
        self.assertEqual(tokens[3].type, TokenType.TERM)
        self.assertEqual(tokens[3].value, "python")
        self.assertEqual(tokens[4].type, TokenType.RPAREN)
        self.assertEqual(tokens[4].value, ")")

    def test_tokenize_with_not_operator(self):
        tokens = self.parser.tokenize("~django")
        self.assertEqual(len(tokens), 2)
        self.assertEqual(tokens[0].type, TokenType.NOT)
        self.assertEqual(tokens[0].value, "~")
        self.assertEqual(tokens[1].type, TokenType.TERM)
        self.assertEqual(tokens[1].value, "django")

    def test_tokenize_special_terms(self):
        tokens = self.parser.tokenize("#read #own")
        self.assertEqual(len(tokens), 3)  # #read, &, #own
        self.assertEqual(tokens[0].type, TokenType.TERM)
        self.assertEqual(tokens[0].value, "#read")
        self.assertEqual(tokens[1].type, TokenType.AND)
        self.assertEqual(tokens[1].value, "&")
        self.assertEqual(tokens[2].type, TokenType.TERM)
        self.assertEqual(tokens[2].value, "#own")

    def test_tokenize_double_quoted_string(self):
        tokens = self.parser.tokenize('#author:"Stephen King"')
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0].type, TokenType.TERM)
        self.assertEqual(tokens[0].value, '#author:"Stephen King"')

    def test_tokenize_single_quoted_string(self):
        tokens = self.parser.tokenize("#author:'J.K. Rowling'")
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens[0].type, TokenType.TERM)
        self.assertEqual(tokens[0].value, "#author:'J.K. Rowling'")

    def test_tokenize_quoted_with_other_terms(self):
        tokens = self.parser.tokenize('#author:"Stephen King" #read')
        self.assertEqual(len(tokens), 3)  # quoted term, &, #read
        self.assertEqual(tokens[0].type, TokenType.TERM)
        self.assertEqual(tokens[0].value, '#author:"Stephen King"')
        self.assertEqual(tokens[1].type, TokenType.AND)
        self.assertEqual(tokens[1].value, "&")
        self.assertEqual(tokens[2].type, TokenType.TERM)
        self.assertEqual(tokens[2].value, "#read")

    def test_tokenize_mixed_quotes_and_operators(self):
        tokens = self.parser.tokenize('(#author:"Stephen King" | #author:"George Orwell") & #en')
        expected_values = [
            "(",
            '#author:"Stephen King"',
            "|",
            '#author:"George Orwell"',
            ")",
            "&",
            "#en",
        ]
        self.assertEqual(len(tokens), len(expected_values))
        for i, expected_value in enumerate(expected_values):
            self.assertEqual(tokens[i].value, expected_value)

    def test_parse_single_term(self):
        expr = self.parser.parse_expression("django")
        assert isinstance(expr, TermNode)  # narrows for mypy
        self.assertEqual(expr.value, "django")

    def test_parse_and_expression(self):
        expr = self.parser.parse_expression("django & python")
        assert isinstance(expr, BinaryOpNode)
        self.assertEqual(expr.operator, TokenType.AND)
        assert isinstance(expr.left, TermNode)
        assert isinstance(expr.right, TermNode)
        self.assertEqual(expr.left.value, "django")
        self.assertEqual(expr.right.value, "python")

    def test_parse_or_expression(self):
        expr = self.parser.parse_expression("django | python")
        assert isinstance(expr, BinaryOpNode)
        self.assertEqual(expr.operator, TokenType.OR)
        assert isinstance(expr.left, TermNode)
        assert isinstance(expr.right, TermNode)
        self.assertEqual(expr.left.value, "django")
        self.assertEqual(expr.right.value, "python")

    def test_parse_not_expression(self):
        expr = self.parser.parse_expression("~django")
        assert isinstance(expr, UnaryOpNode)
        self.assertEqual(expr.operator, TokenType.NOT)
        assert isinstance(expr.operand, TermNode)
        self.assertEqual(expr.operand.value, "django")

    def test_parse_parentheses_expression(self):
        expr = self.parser.parse_expression("(django | python)")
        assert isinstance(expr, BinaryOpNode)
        self.assertEqual(expr.operator, TokenType.OR)

    def test_parse_complex_expression(self):
        expr = self.parser.parse_expression("(django | python) & ~javascript")
        assert isinstance(expr, BinaryOpNode)
        self.assertEqual(expr.operator, TokenType.AND)
        self.assertIsInstance(expr.left, BinaryOpNode)
        self.assertIsInstance(expr.right, UnaryOpNode)

    def test_parse_empty_query(self):
        expr = self.parser.parse_expression("")
        self.assertIsNone(expr)

    def test_parse_chained_not(self):
        expr = self.parser.parse_expression("~~django")
        assert isinstance(expr, UnaryOpNode)
        self.assertEqual(expr.operator, TokenType.NOT)
        assert isinstance(expr.operand, UnaryOpNode)
        self.assertEqual(expr.operand.operator, TokenType.NOT)

    def test_peek_and_consume(self):
        self.parser.tokens = [QueryToken(TokenType.TERM, "django")]
        self.parser.pos = 0

        # Test peek
        token = self.parser.peek()
        assert token is not None
        self.assertEqual(token.value, "django")
        self.assertEqual(self.parser.pos, 0)  # Position unchanged

        # Test consume
        token = self.parser.consume()
        assert token is not None
        self.assertEqual(token.value, "django")
        self.assertEqual(self.parser.pos, 1)  # Position advanced

        # Test peek at end
        token = self.parser.peek()
        self.assertIsNone(token)


def _q_shape(node):
    """Comparable form of a Q: subquery values are compared by their SQL,
    since QuerySets have no equality."""
    if isinstance(node, Q):
        return (node.connector, node.negated, tuple(_q_shape(c) for c in node.children))
    key, value = node
    return (key, str(value.query) if hasattr(value, "query") else value)


class TestBookSearch(TestCase):
    def setUp(self):
        self.book_search = BookSearch()
        self.addTypeEqualityFunc(Q, lambda a, b, msg=None: self.assertEqual(_q_shape(a), _q_shape(b), msg))

    def _extract(self, query):
        return self.book_search._extract_sorting_modifiers_optimized(query)

    def test_extract_sorting_modifiers_no_modifiers(self):
        order_by, cleaned_qs, additional_filter = self._extract("django python")
        self.assertEqual(order_by, "random")
        self.assertEqual(cleaned_qs, "django python")
        self.assertIsNone(additional_filter)

    def test_extract_sorting_modifiers_by_field(self):
        cases = {
            "#by:bought": "purchase_date",
            "#by:year": "first_publish_year",
            "#by:title": "title",
            "#by:pages": "number_of_pages",
            "#by:cost": "purchase_price",
        }
        for modifier, field in cases.items():
            with self.subTest(modifier=modifier):
                order_by, cleaned_qs, additional_filter = self._extract(f"django {modifier}")
                self.assertEqual(order_by, field)
                self.assertEqual(cleaned_qs, "django")
                self.assertIsNone(additional_filter)

    def test_extract_sorting_modifiers_by_read_filters_read_books(self):
        order_by, cleaned_qs, additional_filter = self._extract("django #by:read")
        self.assertEqual(order_by, "latest_read")
        self.assertEqual(cleaned_qs, "django")
        self.assertEqual(additional_filter, self.book_search._read_by(None))

    def test_extract_sorting_modifiers_by_rating_filters_rated_books(self):
        _, _, additional_filter = self._extract("#by:rating")
        self.assertEqual(additional_filter, Q(avg_rating__isnull=False))

    def test_extract_sorting_modifiers_with_desc(self):
        order_by, cleaned_qs, _ = self._extract("python #by:year #desc")
        self.assertEqual(order_by, "-first_publish_year")
        self.assertEqual(cleaned_qs, "python")

    def test_extract_sorting_modifiers_with_asc(self):
        order_by, _, _ = self._extract("django #by:title #asc")
        self.assertEqual(order_by, "title")

    def test_extract_sorting_modifiers_unknown_field_falls_back_to_default(self):
        order_by, cleaned_qs, _ = self._extract("django #by:unknown")
        self.assertEqual(order_by, "random")
        self.assertEqual(cleaned_qs, "django")

    def test_term_to_query_read_filter(self):
        query = self.book_search._term_to_query("#read")
        expected = self.book_search._read_by(None)
        self.assertEqual(query, expected)

    def test_term_to_query_own_filter(self):
        query = self.book_search._term_to_query("#own")
        expected = Q(purchase_date__isnull=False, sale_date__isnull=True)
        self.assertEqual(query, expected)

    def test_term_to_query_sold_filter(self):
        query = self.book_search._term_to_query("#sold")
        self.assertEqual(query, Q(sale_date__isnull=False))

    def test_term_to_query_en_filter(self):
        query = self.book_search._term_to_query("#en")
        expected = Q(language_code="en")
        self.assertEqual(query, expected)

    def test_term_to_query_ru_filter(self):
        query = self.book_search._term_to_query("#ru")
        expected = Q(language_code="ru")
        self.assertEqual(query, expected)

    def test_term_to_query_text_search(self):
        query = self.book_search._term_to_query("django")
        self.assertEqual(query, self.book_search._fts_q('"django"*'))

    def test_term_to_query_list_slug(self):
        query = self.book_search._term_to_query("@Weird-Fiction", reader=1)
        self.assertEqual(query, self.book_search._in_list(list__slug="weird-fiction", list__user_id=1))

    def test_a_list_term_without_a_reader_matches_nothing(self):
        self.assertEqual(self.book_search._term_to_query("@weird-fiction"), Q(pk__in=[]))

    def test_term_to_query_bare_at_sign_matches_everything(self):
        self.assertEqual(self.book_search._term_to_query("@"), Q())

    def test_extract_author_name_simple(self):
        author_name = self.book_search._extract_author_name("#author:King")
        self.assertEqual(author_name, "King")

    def test_extract_author_name_with_spaces(self):
        author_name = self.book_search._extract_author_name("#author:Stephen King")
        self.assertEqual(author_name, "Stephen King")

    def test_extract_author_name_with_double_quotes(self):
        author_name = self.book_search._extract_author_name('#author:"Stephen King"')
        self.assertEqual(author_name, "Stephen King")

    def test_extract_author_name_with_single_quotes(self):
        author_name = self.book_search._extract_author_name("#author:'J.K. Rowling'")
        self.assertEqual(author_name, "J.K. Rowling")

    def test_extract_author_name_with_whitespace(self):
        author_name = self.book_search._extract_author_name("#author: George Orwell ")
        self.assertEqual(author_name, "George Orwell")

    def test_extract_author_name_empty(self):
        author_name = self.book_search._extract_author_name("#author:")
        self.assertEqual(author_name, "")

    def test_extract_author_name_invalid_format(self):
        author_name = self.book_search._extract_author_name("author:King")
        self.assertEqual(author_name, "")

    def test_term_to_query_author_search(self):
        query = self.book_search._term_to_query("#author:King")
        expected = self.book_search._fts_q('author : "King"*')
        self.assertEqual(query, expected)

    def test_term_to_query_author_search_with_quotes(self):
        query = self.book_search._term_to_query('#author:"Stephen King"')
        expected = self.book_search._fts_q('author : "Stephen King"*')
        self.assertEqual(query, expected)

    def test_term_to_query_author_search_empty_name(self):
        query = self.book_search._term_to_query("#author:")
        expected = Q()
        self.assertEqual(query, expected)

    def test_evaluate_expression_term_node(self):
        node = TermNode("#read")
        query = self.book_search._evaluate_expression(node)
        expected = self.book_search._read_by(None)
        self.assertEqual(query, expected)

    def test_evaluate_expression_binary_and_node(self):
        left_node = TermNode("#read")
        right_node = TermNode("#own")
        binary_node = BinaryOpNode(left_node, TokenType.AND, right_node)

        query = self.book_search._evaluate_expression(binary_node)
        expected = self.book_search._read_by(None) & Q(purchase_date__isnull=False, sale_date__isnull=True)
        self.assertEqual(query, expected)

    def test_evaluate_expression_binary_or_node(self):
        left_node = TermNode("#read")
        right_node = TermNode("#own")
        binary_node = BinaryOpNode(left_node, TokenType.OR, right_node)

        query = self.book_search._evaluate_expression(binary_node)
        expected = self.book_search._read_by(None) | Q(purchase_date__isnull=False, sale_date__isnull=True)
        self.assertEqual(query, expected)

    def test_evaluate_expression_unary_not_node(self):
        term_node = TermNode("#read")
        unary_node = UnaryOpNode(TokenType.NOT, term_node)

        query = self.book_search._evaluate_expression(unary_node)
        expected = ~self.book_search._read_by(None)
        self.assertEqual(query, expected)

    def _text(self, term):
        return self.book_search._fts_q(f'"{term}"*')

    def test_query_empty_and_none(self):
        for value in ("", None):
            with self.subTest(value=value):
                self.assertEqual(self.book_search.query(value), (Q(), "random"))

    def test_query_simple_terms_are_anded(self):
        query, order_by = self.book_search.query("django unchained")
        self.assertEqual(query, self._text("django") & self._text("unchained"))
        self.assertEqual(order_by, "relevance")

    def test_query_with_sorting(self):
        query, order_by = self.book_search.query("django #by:title #desc")
        self.assertEqual(order_by, "-title")
        self.assertEqual(query, self._text("django"))

    def test_query_with_not_operator(self):
        query, _ = self.book_search.query("~#read")
        self.assertEqual(query, ~self.book_search._read_by(None))

    def test_query_language_filters_or(self):
        query, _ = self.book_search.query("#en | #ru")
        self.assertEqual(query, Q(language_code="en") | Q(language_code="ru"))

    def test_query_parentheses_precedence(self):
        query, _ = self.book_search.query("(#en | #ru) & #own")
        expected = (Q(language_code="en") | Q(language_code="ru")) & Q(
            purchase_date__isnull=False, sale_date__isnull=True
        )
        self.assertEqual(query, expected)

    def test_query_author_search(self):
        for raw in ('#author:"Terry Pratchett"', "#author:'Terry Pratchett'"):
            with self.subTest(raw=raw):
                query, _ = self.book_search.query(raw)
                self.assertEqual(query, self.book_search._fts_q('author : "Terry Pratchett"*'))

    def test_query_author_search_with_logical_operators(self):
        query, _ = self.book_search.query('#author:"Stephen King" & #read')
        self.assertEqual(query, self.book_search._fts_q('author : "Stephen King"*') & self.book_search._read_by(None))

    def test_query_author_search_with_regular_text(self):
        query, _ = self.book_search.query("#author:King horror")
        self.assertEqual(query, self.book_search._fts_q('author : "King"*') & self._text("horror"))

    def test_query_list_slug_with_filters(self):
        query, _ = self.book_search.query("@horror & #read", reader=1)
        self.assertEqual(
            query,
            self.book_search._in_list(list__slug="horror", list__user_id=1) & self.book_search._read_by(1),
        )


class SearchGrammarTests(TestCase):
    def setUp(self):
        from library.models import Book, Review

        def book(title, **fields):
            b = Book(title=title, author=fields.pop("author", "Someone"), description="", **fields)
            b.save()
            return b

        self.short = book(
            "Short",
            number_of_pages=120,
            first_publish_year=1920,
            language_code="en",
            purchase_date=date(2026, 3, 5),
            isbn="1",
        )
        self.long = book(
            "Long",
            number_of_pages=800,
            first_publish_year=1990,
            language_code="ru",
            purchase_date=date(2025, 12, 31),
            sale_date=date(2026, 1, 15),
            sale_price=1,
        )
        self.bare = book("Bare")
        Review.objects.create(book=self.short, date_read=date(2025, 6, 1), rating=4, review="Lovely", user=owner())
        Review.objects.create(book=self.long, date_read=date(2024, 2, 29), rating=3, review="", user=owner())

    def titles(self, query):
        from library.models import Book

        return sorted(b.title for b in Book.objects.search(query, owner().pk))

    def test_not_read(self):
        self.assertEqual(self.titles("~#read"), ["Bare"])

    def test_negation_after_a_term_means_and(self):
        self.assertEqual(self.titles("#pages>100 ~#read"), [])
        self.assertEqual(self.titles("#pages>100 ~#reviewed"), ["Long"])
        self.assertEqual(self.titles("(#pages>100) ~#reviewed"), ["Long"])

    def test_pages_comparisons(self):
        self.assertEqual(self.titles("#pages<250"), ["Short"])
        self.assertEqual(self.titles("#pages>500"), ["Long"])
        self.assertEqual(self.titles("#pages>=120"), ["Long", "Short"])
        self.assertEqual(self.titles("#pages=120"), ["Short"])
        self.assertEqual(self.titles("#pages:800"), ["Long"])

    def test_year_comparisons(self):
        self.assertEqual(self.titles("#year>=1950"), ["Long"])
        self.assertEqual(self.titles("#year<1950"), ["Short"])

    def test_bought_by_year_month_day_and_range(self):
        self.assertEqual(self.titles("#bought:2026"), ["Short"])
        self.assertEqual(self.titles("#bought:2026-03"), ["Short"])
        self.assertEqual(self.titles("#bought:2026-03-05"), ["Short"])
        self.assertEqual(self.titles("#bought:2026-04"), [])
        self.assertEqual(self.titles("#bought>2025-06"), ["Long", "Short"])
        self.assertEqual(self.titles("#bought>2025"), ["Short"])
        self.assertEqual(self.titles("#bought<=2025"), ["Long"])
        self.assertEqual(self.titles("#bought:2025-12"), ["Long"])

    def test_read_and_sold_by_period(self):
        self.assertEqual(self.titles("#read:2025"), ["Short"])
        self.assertEqual(self.titles("#read<2025"), ["Long"])
        self.assertEqual(self.titles("#read:2024-02-29"), ["Long"])
        self.assertEqual(self.titles("#sold:2026"), ["Long"])

    def test_malformed_values_fall_back_to_text_search(self):
        for query in ("#pages<many", "#bought:soon", "#bought:2026-13", "#read:2025-02-30"):
            with self.subTest(query=query):
                self.assertEqual(self.titles(query), [])

    def test_lang(self):
        self.assertEqual(self.titles("#lang:ru"), ["Long"])
        self.assertEqual(self.titles("#lang:EN"), ["Short"])

    def test_title_only(self):
        self.assertEqual(self.titles("#title:sho"), ["Short"])
        self.assertEqual(self.titles('#title:"Long"'), ["Long"])

    def test_reviewed_needs_review_text(self):
        self.assertEqual(self.titles("#reviewed"), ["Short"])

    def test_id(self):
        self.assertEqual(self.titles(f"#id:{self.short.pk}"), ["Short"])
        self.assertEqual(self.titles(f"#id:{self.short.pk},{self.bare.pk}"), ["Bare", "Short"])
        self.assertEqual(self.titles(f"#id:{self.short.pk},{self.long.pk} & #read:2025"), ["Short"])
        for query in ("#id:", "#id:x", "#id:1,x"):
            with self.subTest(query=query):
                self.assertEqual(self.titles(query), [])

    def test_missing(self):
        self.assertEqual(self.titles("#missing:isbn"), ["Bare", "Long"])
        self.assertEqual(self.titles("#missing:pages"), ["Bare"])
        self.assertEqual(self.titles("#missing:language"), ["Bare"])
        self.assertEqual(self.titles("#missing:year"), ["Bare"])

    def test_combines_with_operators(self):
        self.assertEqual(self.titles("#read & #pages>500"), ["Long"])
        self.assertEqual(self.titles("~#pages<250 & #read"), ["Long"])
        self.assertEqual(self.titles("(#pages<250 | #pages>500) & #bought:2026"), ["Short"])
