import unittest
from unittest.mock import Mock, patch
from django.test import TestCase
from django.db.models import Q

from library.services.book_search import (
    QueryToken,
    QueryParser,
    BookSearch,
    TermNode,
    BinaryOpNode,
    UnaryOpNode,
    TokenType,
)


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
        tokens = self.parser.tokenize(
            '(#author:"Stephen King" | #author:"George Orwell") & #en'
        )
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
        self.assertIsInstance(expr, TermNode)
        self.assertEqual(expr.value, "django")

    def test_parse_and_expression(self):
        expr = self.parser.parse_expression("django & python")
        self.assertIsInstance(expr, BinaryOpNode)
        self.assertEqual(expr.operator, TokenType.AND)
        self.assertIsInstance(expr.left, TermNode)
        self.assertIsInstance(expr.right, TermNode)
        self.assertEqual(expr.left.value, "django")
        self.assertEqual(expr.right.value, "python")

    def test_parse_or_expression(self):
        expr = self.parser.parse_expression("django | python")
        self.assertIsInstance(expr, BinaryOpNode)
        self.assertEqual(expr.operator, TokenType.OR)
        self.assertIsInstance(expr.left, TermNode)
        self.assertIsInstance(expr.right, TermNode)
        self.assertEqual(expr.left.value, "django")
        self.assertEqual(expr.right.value, "python")

    def test_parse_not_expression(self):
        expr = self.parser.parse_expression("~django")
        self.assertIsInstance(expr, UnaryOpNode)
        self.assertEqual(expr.operator, TokenType.NOT)
        self.assertIsInstance(expr.operand, TermNode)
        self.assertEqual(expr.operand.value, "django")

    def test_parse_parentheses_expression(self):
        expr = self.parser.parse_expression("(django | python)")
        self.assertIsInstance(expr, BinaryOpNode)
        self.assertEqual(expr.operator, TokenType.OR)

    def test_parse_complex_expression(self):
        expr = self.parser.parse_expression("(django | python) & ~javascript")
        self.assertIsInstance(expr, BinaryOpNode)
        self.assertEqual(expr.operator, TokenType.AND)
        self.assertIsInstance(expr.left, BinaryOpNode)
        self.assertIsInstance(expr.right, UnaryOpNode)

    def test_parse_empty_query(self):
        expr = self.parser.parse_expression("")
        self.assertIsNone(expr)

    def test_parse_chained_not(self):
        expr = self.parser.parse_expression("~~django")
        self.assertIsInstance(expr, UnaryOpNode)
        self.assertEqual(expr.operator, TokenType.NOT)
        self.assertIsInstance(expr.operand, UnaryOpNode)
        self.assertEqual(expr.operand.operator, TokenType.NOT)

    def test_peek_and_consume(self):
        self.parser.tokens = [QueryToken(TokenType.TERM, "django")]
        self.parser.pos = 0

        # Test peek
        token = self.parser.peek()
        self.assertIsNotNone(token)
        self.assertEqual(token.value, "django")
        self.assertEqual(self.parser.pos, 0)  # Position unchanged

        # Test consume
        token = self.parser.consume()
        self.assertIsNotNone(token)
        self.assertEqual(token.value, "django")
        self.assertEqual(self.parser.pos, 1)  # Position advanced

        # Test peek at end
        token = self.parser.peek()
        self.assertIsNone(token)


class TestBookSearch(TestCase):
    def setUp(self):
        self.book_search = BookSearch()

    def test_extract_sorting_modifiers_no_modifiers(self):
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self.book_search._extract_sorting_modifiers_optimized("django python")
        )
        self.assertIsNone(sort_field)
        self.assertEqual(sort_direction, "desc")
        self.assertEqual(cleaned_qs, "django python")
        self.assertIsNone(additional_filter)

    def test_extract_sorting_modifiers_by_read(self):
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self.book_search._extract_sorting_modifiers_optimized("django #by:read")
        )
        self.assertEqual(sort_field, "latest_read")
        self.assertEqual(sort_direction, "desc")
        self.assertEqual(cleaned_qs, "django")
        self.assertIsNotNone(additional_filter)

    def test_extract_sorting_modifiers_by_bought(self):
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self.book_search._extract_sorting_modifiers_optimized("python #by:bought")
        )
        self.assertEqual(sort_field, "purchase_date")
        self.assertEqual(sort_direction, "desc")
        self.assertEqual(cleaned_qs, "python")
        self.assertIsNone(additional_filter)

    def test_extract_sorting_modifiers_by_year(self):
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self.book_search._extract_sorting_modifiers_optimized("javascript #by:year")
        )
        self.assertEqual(sort_field, "first_publish_year")
        self.assertEqual(sort_direction, "desc")
        self.assertEqual(cleaned_qs, "javascript")
        self.assertIsNone(additional_filter)

    def test_extract_sorting_modifiers_by_title(self):
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self.book_search._extract_sorting_modifiers_optimized("react #by:title")
        )
        self.assertEqual(sort_field, "title")
        self.assertEqual(sort_direction, "desc")
        self.assertEqual(cleaned_qs, "react")
        self.assertIsNone(additional_filter)

    def test_extract_sorting_modifiers_by_pages(self):
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self.book_search._extract_sorting_modifiers_optimized(
                "algorithms #by:pages"
            )
        )
        self.assertEqual(sort_field, "number_of_pages")
        self.assertEqual(sort_direction, "desc")
        self.assertEqual(cleaned_qs, "algorithms")
        self.assertIsNone(additional_filter)

    def test_extract_sorting_modifiers_with_asc(self):
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self.book_search._extract_sorting_modifiers_optimized(
                "django #by:title #asc"
            )
        )
        self.assertEqual(sort_field, "title")
        self.assertEqual(sort_direction, "asc")
        self.assertEqual(cleaned_qs, "django")
        self.assertIsNone(additional_filter)

    def test_extract_sorting_modifiers_with_desc(self):
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self.book_search._extract_sorting_modifiers_optimized(
                "python #by:year #desc"
            )
        )
        self.assertEqual(sort_field, "first_publish_year")
        self.assertEqual(sort_direction, "desc")
        self.assertEqual(cleaned_qs, "python")
        self.assertIsNone(additional_filter)

    def test_extract_sorting_modifiers_unknown_field(self):
        sort_field, sort_direction, cleaned_qs, additional_filter = (
            self.book_search._extract_sorting_modifiers_optimized("django #by:unknown")
        )
        self.assertIsNone(sort_field)
        self.assertEqual(sort_direction, "desc")
        self.assertEqual(cleaned_qs, "django")
        self.assertIsNone(additional_filter)

    def test_term_to_query_read_filter(self):
        query = self.book_search._term_to_query("#read")
        expected = Q(reviews__isnull=False)
        self.assertEqual(query, expected)

    def test_term_to_query_own_filter(self):
        query = self.book_search._term_to_query("#own")
        expected = Q(purchase_date__isnull=False)
        self.assertEqual(query, expected)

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
        expected = (
            Q(title__icontains="django")
            | Q(description__icontains="django")
            | Q(author__icontains="django")
        )
        self.assertEqual(query, expected)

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
        expected = Q(author__icontains="King")
        self.assertEqual(query, expected)

    def test_term_to_query_author_search_with_quotes(self):
        query = self.book_search._term_to_query('#author:"Stephen King"')
        expected = Q(author__icontains="Stephen King")
        self.assertEqual(query, expected)

    def test_term_to_query_author_search_empty_name(self):
        query = self.book_search._term_to_query("#author:")
        expected = Q()
        self.assertEqual(query, expected)

    def test_evaluate_expression_term_node(self):
        node = TermNode("#read")
        query = self.book_search._evaluate_expression(node)
        expected = Q(reviews__isnull=False)
        self.assertEqual(query, expected)

    def test_evaluate_expression_binary_and_node(self):
        left_node = TermNode("#read")
        right_node = TermNode("#own")
        binary_node = BinaryOpNode(left_node, TokenType.AND, right_node)

        query = self.book_search._evaluate_expression(binary_node)
        expected = Q(reviews__isnull=False) & Q(purchase_date__isnull=False)
        self.assertEqual(query, expected)

    def test_evaluate_expression_binary_or_node(self):
        left_node = TermNode("#read")
        right_node = TermNode("#own")
        binary_node = BinaryOpNode(left_node, TokenType.OR, right_node)

        query = self.book_search._evaluate_expression(binary_node)
        expected = Q(reviews__isnull=False) | Q(purchase_date__isnull=False)
        self.assertEqual(query, expected)

    def test_evaluate_expression_unary_not_node(self):
        term_node = TermNode("#read")
        unary_node = UnaryOpNode(TokenType.NOT, term_node)

        query = self.book_search._evaluate_expression(unary_node)
        expected = ~Q(reviews__isnull=False)
        self.assertEqual(query, expected)

    @patch("library.services.book_search.Book.objects")
    def test_query_empty_string(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("")

        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(Q())
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_none_string(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query(None)

        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(Q())
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_simple_term(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("django unchained")

        expected_query = (
            Q(title__icontains="django")
            | Q(description__icontains="django")
            | Q(author__icontains="django")
        ) & (
            Q(title__icontains="unchained")
            | Q(description__icontains="unchained")
            | Q(author__icontains="unchained")
        )
        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_with_sorting(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("django #by:read #asc")

        expected_query = (
            Q(title__icontains="django")
            | Q(description__icontains="django")
            | Q(author__icontains="django")
        ) & Q(reviews__isnull=False)

        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "latest_read"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_complex_expression(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("django & python | #read")

        expected_query = (
            (
                Q(title__icontains="django")
                | Q(description__icontains="django")
                | Q(author__icontains="django")
            )
            & (
                Q(title__icontains="python")
                | Q(description__icontains="python")
                | Q(author__icontains="python")
            )
        ) | Q(reviews__isnull=False)

        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_with_not_operator(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("~#read")

        expected_query = ~Q(reviews__isnull=False)

        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_language_filters(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("#en | #ru")

        expected_query = Q(language_code="en") | Q(language_code="ru")

        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_parentheses_precedence(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("(django | python) & #read")

        expected_query = (
            (
                Q(title__icontains="django")
                | Q(description__icontains="django")
                | Q(author__icontains="django")
            )
            | (
                Q(title__icontains="python")
                | Q(description__icontains="python")
                | Q(author__icontains="python")
            )
        ) & Q(reviews__isnull=False)

        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_author_search_simple(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("#author:King")

        expected_query = Q(author__icontains="King")
        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_author_search_with_quotes(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query('#author:"Stephen King"')

        expected_query = Q(author__icontains="Stephen King")
        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_author_search_with_logical_operators(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("#author:King & #read")

        expected_query = Q(author__icontains="King") & Q(reviews__isnull=False)
        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_author_search_with_sorting(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("#author:Orwell #by:year #desc")

        expected_query = Q(author__icontains="Orwell")
        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "-first_publish_year"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_author_search_complex_expression(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("(#author:King | #author:Orwell) & #en")

        expected_query = (
            Q(author__icontains="King") | Q(author__icontains="Orwell")
        ) & Q(language_code="en")
        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)

    @patch("library.services.book_search.Book.objects")
    def test_query_author_search_with_regular_text(self, mock_objects):
        mock_queryset = Mock()
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.return_value = (
            mock_queryset
        )

        result = self.book_search.query("#author:King horror")

        expected_query = Q(author__icontains="King") & (
            Q(title__icontains="horror")
            | Q(description__icontains="horror")
            | Q(author__icontains="horror")
        )
        mock_objects.annotate.assert_called_once()
        mock_objects.annotate.return_value.filter.assert_called_once_with(
            expected_query
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.assert_called_once_with(
            "title"
        )
        mock_objects.annotate.return_value.filter.return_value.order_by.return_value.distinct.assert_called_once()
        self.assertEqual(result, mock_queryset)


if __name__ == "__main__":
    unittest.main()


class TestLists(TestCase):
    def setUp(self):
        from library.models import Book

        self.books = [
            self._make_book(f"Book {i}") for i in range(4)
        ]
        self.ids = [b.id for b in self.books]

    def _make_book(self, title):
        from library.models import Book

        book = Book(title=title, author="Author", description="")
        book.save(image_link_changed=False, generate_embedding=False)
        return book

    def _order(self, list_):
        return [a.book_id for a in list_.ordered_assignments()]

    def test_add_books_appends_in_order(self):
        from library.services import lists

        list_ = lists.create_list("Favourites")
        self.assertEqual(lists.add_books(list_, self.ids), 4)
        self.assertEqual(self._order(list_), self.ids)

    def test_add_books_is_idempotent(self):
        from library.services import lists

        list_ = lists.create_list("Favourites")
        lists.add_books(list_, self.ids[:2])
        self.assertEqual(lists.add_books(list_, self.ids[:3]), 1)
        self.assertEqual(self._order(list_), self.ids[:3])

    def test_book_can_be_in_many_lists(self):
        from library.services import lists

        a, b = lists.create_list("A"), lists.create_list("B")
        lists.add_books(a, self.ids)
        lists.add_books(b, self.ids[:1])
        self.assertEqual(self.books[0].list_assignments.count(), 2)

    def test_move_book_to_top_middle_bottom(self):
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        b0, b1, b2, b3 = self.ids

        lists.move_book(list_, b3, before_id=b0)
        self.assertEqual(self._order(list_), [b3, b0, b1, b2])

        lists.move_book(list_, b3, after_id=b1)
        self.assertEqual(self._order(list_), [b0, b1, b3, b2])

        lists.move_book(list_, b0, after_id=b2)
        self.assertEqual(self._order(list_), [b1, b3, b2, b0])

    def test_move_book_requires_exactly_one_anchor(self):
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        with self.assertRaises(ValueError):
            lists.move_book(list_, self.ids[0])
        with self.assertRaises(ValueError):
            lists.move_book(list_, self.ids[0], before_id=self.ids[1], after_id=self.ids[2])

    def test_remove_book_keeps_book(self):
        from library.models import Book
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        lists.remove_book(list_, self.ids[1])
        self.assertEqual(self._order(list_), [self.ids[0], self.ids[2], self.ids[3]])
        self.assertTrue(Book.objects.filter(pk=self.ids[1]).exists())

    def test_delete_list_keeps_books_and_other_lists(self):
        from library.models import Book, List, ListAssignment
        from library.services import lists

        doomed, other = lists.create_list("Doomed"), lists.create_list("Other")
        lists.add_books(doomed, self.ids)
        lists.add_books(other, self.ids[:2])

        doomed.delete()

        self.assertEqual(Book.objects.count(), 4)
        self.assertTrue(List.objects.filter(pk=other.pk).exists())
        self.assertEqual(ListAssignment.objects.count(), 2)
        self.assertEqual(self._order(other), self.ids[:2])

    def test_delete_book_removes_only_its_assignments(self):
        from library.models import List
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        self.books[0].delete()
        self.assertTrue(List.objects.filter(pk=list_.pk).exists())
        self.assertEqual(self._order(list_), self.ids[1:])


class TestListViews(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from library.models import Book

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.books = []
        for i in range(3):
            book = Book(title=f"Book {i}", author="Author", description="")
            book.save(image_link_changed=False, generate_embedding=False)
            self.books.append(book)
        self.ids = [b.id for b in self.books]

    def _order(self, list_):
        return [a.book_id for a in list_.ordered_assignments()]

    def test_login_required(self):
        from django.test import Client
        from django.urls import reverse

        response = Client().get(reverse("library:list_index"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response.url)

    def test_index_lists_names_and_counts(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("Sci-fi")
        lists.add_books(list_, self.ids[:2])
        response = self.client.get(reverse("library:list_index"))
        self.assertContains(response, "Sci-fi")
        self.assertContains(response, "2 books")

    def test_create_list_redirects_to_detail(self):
        from django.urls import reverse
        from library.models import List

        response = self.client.post(reverse("library:list_create"), {"name": "  Reading  "})
        list_ = List.objects.get()
        self.assertEqual(list_.name, "Reading")
        self.assertRedirects(response, reverse("library:list_detail", args=(list_.pk,)))

    def test_create_list_rejects_blank_name(self):
        from django.urls import reverse
        from library.models import List

        response = self.client.post(reverse("library:list_create"), {"name": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(List.objects.exists())

    def test_detail_shows_books_in_order(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, list(reversed(self.ids)))
        response = self.client.get(reverse("library:list_detail", args=(list_.pk,)))
        content = response.content.decode()
        self.assertLess(content.index("Book 2"), content.index("Book 0"))

    def test_rename(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("Old")
        self.client.post(reverse("library:list_rename", args=(list_.pk,)), {"name": "New"})
        list_.refresh_from_db()
        self.assertEqual(list_.name, "New")

    def test_delete_list_keeps_books(self):
        from django.urls import reverse
        from library.models import Book, List
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        response = self.client.post(
            reverse("library:list_delete", args=(list_.pk,)), HTTP_HX_REQUEST="true"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Redirect"], reverse("library:list_index"))
        self.assertFalse(List.objects.exists())
        self.assertEqual(Book.objects.count(), 3)

    def test_add_books_to_existing_list_from_detail_page(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        response = self.client.post(
            reverse("library:list_add_books", args=(list_.pk,)),
            {"book_ids": [self.ids[1], self.ids[0], 9999, "junk"]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._order(list_), [self.ids[1], self.ids[0]])

    def test_add_books_creates_new_list(self):
        from django.urls import reverse
        from library.models import List

        response = self.client.post(
            reverse("library:list_add_books"),
            {"book_ids": self.ids, "new_list_name": "Fresh"},
        )
        self.assertContains(response, "Added 3 books")
        self.assertEqual(self._order(List.objects.get(name="Fresh")), self.ids)

    def test_add_books_to_existing_list_by_post_param(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:1])
        response = self.client.post(
            reverse("library:list_add_books"),
            {"book_ids": self.ids, "list_id": list_.pk},
        )
        self.assertContains(response, "Added 2 books")

    def test_add_books_without_list_or_name_is_rejected(self):
        from django.urls import reverse
        from library.models import List

        response = self.client.post(reverse("library:list_add_books"), {"book_ids": self.ids})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(List.objects.exists())

    def test_remove_book(self):
        from django.urls import reverse
        from library.models import Book
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        self.client.post(reverse("library:list_remove_book", args=(list_.pk, self.ids[1])))
        self.assertEqual(self._order(list_), [self.ids[0], self.ids[2]])
        self.assertTrue(Book.objects.filter(pk=self.ids[1]).exists())

    def test_move_book(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        url = reverse("library:list_move_book", args=(list_.pk, self.ids[2]))
        response = self.client.post(url, {"before": self.ids[0]})
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self._order(list_), [self.ids[2], self.ids[0], self.ids[1]])

    def test_move_book_bad_requests(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:2])
        url = reverse("library:list_move_book", args=(list_.pk, self.ids[0]))
        self.assertEqual(self.client.post(url, {}).status_code, 400)
        self.assertEqual(self.client.post(url, {"after": "abc"}).status_code, 400)
        # neighbour not in this list
        self.assertEqual(self.client.post(url, {"after": self.ids[2]}).status_code, 400)

    def test_book_search_excludes_books_already_in_list(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:1])
        response = self.client.get(
            reverse("library:list_book_search", args=(list_.pk,)), {"q": "Book"}
        )
        self.assertNotContains(response, "Book 0")
        self.assertContains(response, "Book 1")
        self.assertContains(response, "Book 2")

    def test_book_search_empty_query_returns_nothing(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        response = self.client.get(reverse("library:list_book_search", args=(list_.pk,)))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Book")

    def test_unknown_list_is_404(self):
        from django.urls import reverse

        self.assertEqual(self.client.get(reverse("library:list_detail", args=(999,))).status_code, 404)

    def test_detail_page_has_reorder_hooks(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:2])
        response = self.client.get(reverse("library:list_detail", args=(list_.pk,)))
        self.assertContains(response, "library/js/sortable.min.js")
        # the script rewrites the trailing "/books/0/move" with the moved book's id
        self.assertContains(
            response, f'data-move-url="{reverse("library:list_move_book", args=(list_.pk, 0))}"'
        )
        self.assertContains(response, 'class="drag-handle"', count=2)
        self.assertContains(response, f'data-book-id="{self.ids[0]}"')

    def test_book_list_has_selection_ui_with_lists(self):
        from django.urls import reverse
        from library.services import lists

        lists.create_list("Sci-fi")
        response = self.client.get(reverse("library:book_list"))
        self.assertContains(response, 'class="book-select"', count=3)
        self.assertContains(response, f'value="{self.ids[0]}"')
        self.assertContains(response, 'name="list_id"')
        self.assertContains(response, ">Sci-fi</option>")
        self.assertContains(response, reverse("library:list_add_books"))

    def test_book_list_htmx_partial_has_checkboxes_but_no_bar(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_list"), HTTP_HX_REQUEST="true")
        self.assertContains(response, 'class="book-select"', count=3)
        self.assertNotContains(response, 'name="list_id"')

    def _review(self, book, rating):
        from datetime import date
        from library.models import Review

        return Review.objects.create(book=book, date_read=date(2024, 1, 1), rating=rating)

    def _detail(self, list_):
        from django.urls import reverse

        return self.client.get(reverse("library:list_detail", args=(list_.pk,)))

    def test_detail_shows_average_rating_stars_like_main_listing(self):
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        self._review(self.books[0], 4)
        self._review(self.books[0], 5)  # avg 4.5 -> 4 whole stars, as in the main listing
        self._review(self.books[1], None)  # read but unrated -> no stars
        # books[2] is unread -> no stars

        html = self._detail(list_).content.decode()
        rows = html.split('class="event list-item')[1:]
        stars = [row.split('list-item-rating">')[1].split("</small>")[0].strip() for row in rows]
        self.assertEqual(stars, ["⭑⭑⭑⭑", "", ""])

    def test_detail_shows_other_lists_for_each_book(self):
        from library.services import lists

        current, zeta, alpha = (lists.create_list(n) for n in ("Current", "Zeta", "Alpha"))
        lists.add_books(current, self.ids[:2])
        lists.add_books(zeta, self.ids[:1])
        lists.add_books(alpha, self.ids[:1])

        response = self._detail(current)
        content = response.content.decode()
        self.assertEqual(content.count("also in lists:"), 1)  # only the first book is elsewhere
        self.assertContains(response, f'href="/library/lists/{alpha.pk}">Alpha</a>')
        self.assertContains(response, f'href="/library/lists/{zeta.pk}">Zeta</a>')
        self.assertLess(content.index(">Alpha</a>"), content.index(">Zeta</a>"))  # sorted by name

    def test_detail_does_not_list_current_list_as_other(self):
        from library.services import lists

        current = lists.create_list("Current")
        lists.add_books(current, self.ids)
        response = self._detail(current)
        self.assertNotContains(response, "also in lists:")

    def test_detail_query_count_does_not_grow_with_books(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from library.services import lists

        other = lists.create_list("Other")
        small, big = lists.create_list("Small"), lists.create_list("Big")
        lists.add_books(small, self.ids[:1])
        lists.add_books(big, self.ids)
        lists.add_books(other, self.ids)
        for book in self.books:
            self._review(book, 3)

        with CaptureQueriesContext(connection) as small_ctx:
            self._detail(small)
        with CaptureQueriesContext(connection) as big_ctx:
            self._detail(big)
        self.assertEqual(len(small_ctx), len(big_ctx))

    def test_book_detail_shows_lists_the_book_is_in(self):
        from django.urls import reverse
        from library.services import lists

        zeta, alpha, unrelated = (lists.create_list(n) for n in ("Zeta", "Alpha", "Unrelated"))
        lists.add_books(zeta, self.ids[:1])
        lists.add_books(alpha, self.ids[:1])
        lists.add_books(unrelated, self.ids[1:])

        response = self.client.get(reverse("library:book_detail", args=(self.ids[0],)))
        content = response.content.decode()
        self.assertContains(response, "In lists:")
        self.assertContains(response, f'href="{reverse("library:list_detail", args=(alpha.pk,))}">Alpha</a>')
        self.assertContains(response, f'href="{reverse("library:list_detail", args=(zeta.pk,))}">Zeta</a>')
        self.assertLess(content.index(">Alpha</a>"), content.index(">Zeta</a>"))  # sorted by name
        self.assertNotContains(response, "Unrelated")

    def test_book_detail_omits_in_lists_when_book_is_in_none(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_detail", args=(self.ids[0],)))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "In lists:")

