import unittest
from datetime import date, timedelta
from unittest.mock import Mock, patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from django.urls import reverse
from django.db.models import Q
from django.urls import reverse

from library.models import ApiToken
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
        self.addTypeEqualityFunc(
            Q, lambda a, b, msg=None: self.assertEqual(_q_shape(a), _q_shape(b), msg)
        )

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
        self.assertEqual(additional_filter, Q(reviews__isnull=False))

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
        expected = Q(reviews__isnull=False)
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
        query = self.book_search._term_to_query("@Weird-Fiction")
        self.assertEqual(query, self.book_search._in_list(list__slug="weird-fiction"))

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
        expected = Q(reviews__isnull=False)
        self.assertEqual(query, expected)

    def test_evaluate_expression_binary_and_node(self):
        left_node = TermNode("#read")
        right_node = TermNode("#own")
        binary_node = BinaryOpNode(left_node, TokenType.AND, right_node)

        query = self.book_search._evaluate_expression(binary_node)
        expected = Q(reviews__isnull=False) & Q(purchase_date__isnull=False, sale_date__isnull=True)
        self.assertEqual(query, expected)

    def test_evaluate_expression_binary_or_node(self):
        left_node = TermNode("#read")
        right_node = TermNode("#own")
        binary_node = BinaryOpNode(left_node, TokenType.OR, right_node)

        query = self.book_search._evaluate_expression(binary_node)
        expected = Q(reviews__isnull=False) | Q(purchase_date__isnull=False, sale_date__isnull=True)
        self.assertEqual(query, expected)

    def test_evaluate_expression_unary_not_node(self):
        term_node = TermNode("#read")
        unary_node = UnaryOpNode(TokenType.NOT, term_node)

        query = self.book_search._evaluate_expression(unary_node)
        expected = ~Q(reviews__isnull=False)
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
        self.assertEqual(query, ~Q(reviews__isnull=False))

    def test_query_language_filters_or(self):
        query, _ = self.book_search.query("#en | #ru")
        self.assertEqual(query, Q(language_code="en") | Q(language_code="ru"))

    def test_query_parentheses_precedence(self):
        query, _ = self.book_search.query("(#en | #ru) & #own")
        expected = (Q(language_code="en") | Q(language_code="ru")) & Q(purchase_date__isnull=False, sale_date__isnull=True)
        self.assertEqual(query, expected)

    def test_query_author_search(self):
        for raw in ('#author:"Terry Pratchett"', "#author:'Terry Pratchett'"):
            with self.subTest(raw=raw):
                query, _ = self.book_search.query(raw)
                self.assertEqual(query, self.book_search._fts_q('author : "Terry Pratchett"*'))

    def test_query_author_search_with_logical_operators(self):
        query, _ = self.book_search.query('#author:"Stephen King" & #read')
        self.assertEqual(
            query, self.book_search._fts_q('author : "Stephen King"*') & Q(reviews__isnull=False)
        )

    def test_query_author_search_with_regular_text(self):
        query, _ = self.book_search.query("#author:King horror")
        self.assertEqual(query, self.book_search._fts_q('author : "King"*') & self._text("horror"))

    def test_query_list_slug_with_filters(self):
        query, _ = self.book_search.query("@horror & #read")
        self.assertEqual(
            query,
            self.book_search._in_list(list__slug="horror") & Q(reviews__isnull=False),
        )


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
        book.save()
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
            book.save()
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

    def test_index_shows_book_covers_per_list(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("Sci-fi")
        lists.add_books(list_, self.ids)
        response = self.client.get(reverse("library:list_index"))
        covers = response.context["lists"][0].covers
        self.assertEqual(len(covers), min(len(self.ids), lists.COVERS_PER_LIST))
        self.assertContains(response, "list-card-covers")

    def test_index_orders_lists_by_book_count_descending(self):
        from django.urls import reverse
        from library.services import lists

        small, big, empty = lists.create_list("A small"), lists.create_list("B big"), lists.create_list("C empty")
        lists.add_books(small, self.ids[:1])
        lists.add_books(big, self.ids[:2])
        response = self.client.get(reverse("library:list_index"))
        self.assertEqual([x.pk for x in response.context["lists"]], [big.pk, small.pk, empty.pk])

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

    def test_index_has_delete_button_per_list(self):
        from django.urls import reverse
        from library.services import lists

        a, b = lists.create_list("A"), lists.create_list("B")
        response = self.client.get(reverse("library:list_index"))
        for list_ in (a, b):
            self.assertContains(response, f'hx-post="{reverse("library:list_delete", args=(list_.pk,))}"')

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
        self.assertNotContains(response, f'href="{reverse("library:list_detail", args=(unrelated.pk,))}"')

    def test_book_detail_has_remove_from_list_control(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:1])
        response = self.client.get(reverse("library:book_detail", args=(self.ids[0],)))
        self.assertContains(
            response,
            f'hx-post="{reverse("library:book_remove_from_list", args=(self.ids[0], list_.pk))}"',
        )

    def test_book_detail_offers_only_lists_the_book_is_not_in(self):
        from django.urls import reverse
        from library.services import lists

        member, other = lists.create_list("Member"), lists.create_list("Other")
        lists.add_books(member, self.ids[:1])
        response = self.client.get(reverse("library:book_detail", args=(self.ids[0],)))
        self.assertEqual([l.pk for l in response.context["available_lists"]], [other.pk])
        self.assertContains(response, f'<option value="{other.pk}">Other</option>')
        self.assertNotContains(response, f'<option value="{member.pk}">')

    def test_add_to_existing_list_from_book_page(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[1:2])
        response = self.client.post(
            reverse("library:book_add_to_list", args=(self.ids[0],)),
            {"list_id": list_.pk},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response["HX-Refresh"], "true")
        self.assertEqual(self._order(list_), [self.ids[1], self.ids[0]])

    def test_add_to_new_list_from_book_page(self):
        from django.urls import reverse
        from library.models import List

        self.client.post(
            reverse("library:book_add_to_list", args=(self.ids[0],)),
            {"list_id": "", "new_list_name": "  Fresh List "},
        )
        list_ = List.objects.get(slug="fresh-list")
        self.assertEqual(list_.name, "Fresh List")
        self.assertEqual(self._order(list_), [self.ids[0]])

    def test_add_to_list_from_book_page_is_idempotent(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        url = reverse("library:book_add_to_list", args=(self.ids[0],))
        for _ in range(2):
            self.client.post(url, {"list_id": list_.pk})
        self.assertEqual(self._order(list_), [self.ids[0]])

    def test_add_to_list_from_book_page_rejects_bad_input(self):
        from django.urls import reverse
        from library.models import List

        url = reverse("library:book_add_to_list", args=(self.ids[0],))
        self.assertEqual(self.client.post(url, {}).status_code, 400)
        self.assertEqual(self.client.post(url, {"new_list_name": "   "}).status_code, 400)
        self.assertEqual(self.client.post(url, {"list_id": "abc"}).status_code, 400)
        self.assertEqual(self.client.post(url, {"list_id": "999"}).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 405)
        missing_book = reverse("library:book_add_to_list", args=(99999,))
        self.assertEqual(self.client.post(missing_book, {"list_id": "1"}).status_code, 404)
        self.assertFalse(List.objects.exists())

    def test_remove_from_list_on_book_page_keeps_other_memberships(self):
        from django.urls import reverse
        from library.services import lists

        keep, drop = lists.create_list("Keep"), lists.create_list("Drop")
        for l in (keep, drop):
            lists.add_books(l, self.ids[:2])

        response = self.client.post(
            reverse("library:book_remove_from_list", args=(self.ids[0], drop.pk)),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Refresh"], "true")
        self.assertEqual(self._order(drop), [self.ids[1]])
        self.assertEqual(self._order(keep), self.ids[:2])

    def test_remove_from_list_on_book_page_requires_post_and_existing_list(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        url = reverse("library:book_remove_from_list", args=(self.ids[0], list_.pk))
        self.assertEqual(self.client.get(url).status_code, 405)
        missing = reverse("library:book_remove_from_list", args=(self.ids[0], 999))
        self.assertEqual(self.client.post(missing).status_code, 404)

    def test_book_detail_omits_in_lists_when_book_is_in_none(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_detail", args=(self.ids[0],)))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "In lists:")



class TestListSlugs(TestCase):
    def test_slug_derived_from_name(self):
        from library.services import lists

        self.assertEqual(lists.create_list("Weird Fiction").slug, "weird-fiction")

    def test_slug_collision_gets_numeric_suffix(self):
        from library.services import lists

        first = lists.create_list("Sci-Fi")
        second = lists.create_list("Sci Fi")
        self.assertEqual((first.slug, second.slug), ("sci-fi", "sci-fi-2"))

    def test_rename_reslugs_even_with_update_fields(self):
        from library.services import lists

        list_ = lists.create_list("Old Name")
        list_.name = "New Name"
        list_.save(update_fields=["name"])
        list_.refresh_from_db()
        self.assertEqual(list_.slug, "new-name")

    def test_resaving_does_not_change_own_slug(self):
        from library.services import lists

        list_ = lists.create_list("Horror")
        list_.save()
        self.assertEqual(list_.slug, "horror")

    def test_unsluggable_name_gets_fallback(self):
        from library.services import lists

        self.assertEqual(lists.create_list("!!!").slug, "list")


class ListsInSearchAndRenderingMixin:
    def setUp(self):
        from django.contrib.auth import get_user_model
        from library.models import Book, Review
        from library.services import lists
        import datetime

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))

        def make(title, description=""):
            book = Book(title=title, author="Author", description=description)
            book.save()
            return book

        self.make = make
        self.horror_read = make("Alpha")
        self.horror_unread = make("Beta")
        self.scifi = make("Gamma")
        self.none = make("Delta")
        Review.objects.create(book=self.horror_read, date_read=datetime.date(2024, 1, 1), rating=5)

        self.horror = lists.create_list("Weird Horror")
        self.sci_fi = lists.create_list("Sci Fi")
        lists.add_books(self.horror, [self.horror_read.pk, self.horror_unread.pk])
        lists.add_books(self.sci_fi, [self.scifi.pk])


class TestListSearch(ListsInSearchAndRenderingMixin, TestCase):
    def _titles(self, query):
        from library.models import Book

        return sorted(Book.objects.search(query).values_list("title", flat=True))

    def test_at_slug_matches_list_members(self):
        self.assertEqual(self._titles("@weird-horror"), ["Alpha", "Beta"])

    def test_at_slug_is_exact_not_prefix(self):
        self.assertEqual(self._titles("@weird"), [])

    def test_at_slug_is_case_insensitive(self):
        self.assertEqual(self._titles("@Weird-Horror"), ["Alpha", "Beta"])

    def test_unknown_slug_matches_nothing(self):
        self.assertEqual(self._titles("@nope"), [])

    def test_and_of_lists_matches_books_in_both(self):
        from library.services import lists

        lists.add_books(self.sci_fi, [self.horror_read.pk])
        self.assertEqual(self._titles("@weird-horror & @sci-fi"), ["Alpha"])
        self.assertEqual(self._titles("@weird-horror @sci-fi"), ["Alpha"])  # implicit AND

    def test_and_of_lists_with_no_overlap_is_empty(self):
        self.assertEqual(self._titles("@weird-horror & @sci-fi"), [])

    def test_in_one_list_but_not_another(self):
        from library.services import lists

        lists.add_books(self.sci_fi, [self.horror_read.pk])
        self.assertEqual(self._titles("@weird-horror & ~@sci-fi"), ["Beta"])

    def test_three_lists_anded(self):
        from library.services import lists

        third = lists.create_list("Third")
        lists.add_books(self.sci_fi, [self.horror_read.pk, self.horror_unread.pk])
        lists.add_books(third, [self.horror_read.pk])
        self.assertEqual(self._titles("@weird-horror & @sci-fi & @third"), ["Alpha"])

    def test_plain_terms_may_match_different_lists_of_the_same_book(self):
        from library.services import lists

        lists.add_books(self.sci_fi, [self.horror_read.pk])
        self.assertEqual(self._titles("horror sci"), ["Alpha"])

    def test_negated_list(self):
        self.assertEqual(self._titles("~@weird-horror"), ["Delta", "Gamma"])

    def test_or_of_lists(self):
        self.assertEqual(self._titles("@weird-horror | @sci-fi"), ["Alpha", "Beta", "Gamma"])

    def test_list_combined_with_filter(self):
        self.assertEqual(self._titles("@weird-horror & #read"), ["Alpha"])

    def test_book_in_two_matching_lists_appears_once(self):
        from library.services import lists

        lists.add_books(self.sci_fi, [self.horror_read.pk])
        self.assertEqual(self._titles("@weird-horror | @sci-fi").count("Alpha"), 1)

    def test_plain_term_matches_list_name(self):
        self.assertEqual(self._titles("horror"), ["Alpha", "Beta"])

    def test_search_help_documents_list_syntax(self):
        from library.services.book_search import BookSearch

        self.assertIn("@list-name", BookSearch.__doc__)


class TestListChips(ListsInSearchAndRenderingMixin, TestCase):
    def test_grid_shows_chips_linking_to_search(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_list"))
        self.assertContains(response, 'href="/library/?search=%40weird-horror">@weird-horror</a>', count=2)
        self.assertContains(response, ">@sci-fi</a>", count=1)

    def test_chip_href_actually_filters_the_grid(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_list"), {"search": "@sci-fi"})
        self.assertContains(response, "Gamma")
        self.assertNotContains(response, "Alpha")

    def test_detail_shows_lists_as_pills_not_description_chips(self):
        from django.urls import reverse

        self.horror_read.description = "A story."
        self.horror_read.save()
        response = self.client.get(reverse("library:book_detail", args=(self.horror_read.pk,)))
        self.assertContains(response, "A story.")
        self.assertContains(response, "list-pill")
        self.assertNotContains(response, "list-chips")

    def test_book_without_lists_has_no_chip_paragraph(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_detail", args=(self.none.pk,)))
        self.assertNotContains(response, "list-chips")

    def test_stray_hash_word_in_description_is_not_a_heading_or_link(self):
        from django.urls import reverse

        self.none.description = "Read this #fiction book"
        self.none.save()
        response = self.client.get(reverse("library:book_detail", args=(self.none.pk,)))
        self.assertContains(response, "Read this #fiction book")
        self.assertNotContains(response, "<h1>")

    def test_grid_list_queries_do_not_grow_with_books(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from django.urls import reverse
        from library.services import lists

        def list_queries():
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(reverse("library:book_list"))
            # other per-book queries (ratings, thumbnails) pre-date lists
            return len([q for q in ctx.captured_queries if "library_listassignment" in q["sql"]])

        before = list_queries()
        for i in range(6):
            book = self.make(f"Extra {i}")
            lists.add_books(self.horror, [book.pk])
            lists.add_books(self.sci_fi, [book.pk])
        self.assertEqual(list_queries(), before)


class TestTagsToListsMigration(TestCase):
    def setUp(self):
        import importlib

        self.migration = importlib.import_module("library.migrations.0022_tags_to_lists")

    def test_tag_to_name_keeps_leading_digits_intact(self):
        self.assertEqual(self.migration.tag_to_name("#19th-century"), "19th Century")
        self.assertEqual(self.migration.tag_to_name("#weird-fiction"), "Weird Fiction")
        self.assertEqual(self.migration.tag_to_name("#German-idealism"), "German Idealism")

    def test_strip_tags_removes_leading_tag_line(self):
        text = "#fiction #horror #4s\nA story about #things."
        self.assertEqual(self.migration.strip_tags(text), "A story about .")

    def test_collect_tags_skips_reserved_and_merges_case(self):
        tags = self.migration.collect_tags(
            [
                (1, "#fiction #5s #read"),
                (2, "#Fiction #German-idealism"),
                (3, None),
            ]
        )
        self.assertEqual(dict(tags), {"#fiction": {1, 2}, "#german-idealism": {2}})

    def _run(self, forward=True):
        from django.apps import apps

        fn = self.migration.tags_to_lists if forward else self.migration.lists_to_tags
        fn(apps, None)

    def _book(self, title, description):
        from library.models import Book

        book = Book(title=title, author="A", description=description)
        book.save()
        return book

    def test_forward_creates_lists_for_shared_tags_only_and_strips_descriptions(self):
        from library.models import Book, List

        a = self._book("A", "#fiction #horror #5s\nText A")
        b = self._book("B", "#fiction #solo\nText B")
        c = self._book("C", "#horror\nText C")

        self._run()

        self.assertEqual(set(List.objects.values_list("slug", flat=True)), {"fiction", "horror"})
        self.assertEqual({x.pk for x in List.objects.get(slug="fiction").books.all()}, {a.pk, b.pk})
        self.assertEqual({x.pk for x in List.objects.get(slug="horror").books.all()}, {a.pk, c.pk})
        self.assertEqual(
            list(Book.objects.order_by("title").values_list("description", flat=True)),
            ["Text A", "Text B", "Text C"],
        )

    def test_forward_merges_into_existing_list_and_keeps_its_order(self):
        from library.models import List
        from library.services import lists

        existing = lists.create_list("Southern Gothic")
        first = self._book("First", "")
        lists.add_books(existing, [first.pk])
        a = self._book("A", "#southern-gothic")
        b = self._book("B", "#southern-gothic")

        self._run()

        self.assertEqual(List.objects.count(), 1)
        self.assertEqual(
            [x.book_id for x in existing.ordered_assignments()], [first.pk, a.pk, b.pk]
        )

    def test_reverse_prepends_list_slugs(self):
        from library.services import lists

        book = self._book("A", "Text")
        for name in ("Zeta", "Alpha"):
            lists.add_books(lists.create_list(name), [book.pk])

        self._run(forward=False)

        book.refresh_from_db()
        self.assertEqual(book.description, "#alpha #zeta\nText")


class TestLibraryStats(TestCase):
    def _make_book(
        self,
        title,
        purchase_date=None,
        purchase_price=None,
        number_of_pages=None,
        author="Author",
        language_code=None,
        sale_date=None,
        sale_price=None,
    ):
        from library.models import Book

        book = Book(
            title=title,
            author=author,
            language_code=language_code,
            description="",
            purchase_date=purchase_date,
            purchase_price=purchase_price,
            number_of_pages=number_of_pages,
            sale_date=sale_date,
            sale_price=sale_price,
        )
        book.save()
        return book

    def _add_review(self, book, date_read, rating=None):
        from library.models import Review

        return Review.objects.create(book=book, date_read=date_read, rating=rating)

    def _monthly_pages(self, start_year=2023, today=date(2023, 12, 15)):
        from library.services.library_stats import get_monthly_pages_read

        return {r["month"][:7]: r for r in get_monthly_pages_read(start_year, today=today)}

    def test_monthly_pages_spread_over_twenty_pages_a_day(self):
        a = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=20)
        self._add_review(a, date(2023, 3, 1))
        b = self._make_book("B", date(2023, 1, 1), 100, number_of_pages=400)
        self._add_review(b, date(2023, 6, 1))  # 92 days later: 400 / 20 = 20 days

        rows = self._monthly_pages()

        self.assertEqual(rows["2023-03"]["pages"], 20)
        self.assertEqual(rows["2023-05"]["pages"], 20 * 19)  # May 13-31
        self.assertEqual(rows["2023-06"]["pages"], 20)  # Jun 1
        self.assertEqual(rows["2023-05"]["books"], 0)
        self.assertEqual(rows["2023-06"]["books"], 1)

    def test_monthly_pages_list_the_books_behind_each_month(self):
        a = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=20)
        self._add_review(a, date(2023, 3, 1))
        b = self._make_book("B", date(2023, 1, 1), 100, number_of_pages=400)
        self._add_review(b, date(2023, 6, 1))

        rows = self._monthly_pages()

        self.assertEqual(rows["2023-03"]["items"], [{"id": a.pk, "title": "A", "pages": 20}])
        self.assertEqual(rows["2023-05"]["items"], [{"id": b.pk, "title": "B", "pages": 380}])
        self.assertEqual(rows["2023-04"]["items"], [])

    def test_monthly_pages_never_reach_past_the_previous_read(self):
        a = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=20)
        self._add_review(a, date(2023, 3, 28))
        b = self._make_book("B", date(2023, 1, 1), 100, number_of_pages=400)
        self._add_review(b, date(2023, 4, 2))  # 5 days after A: 80 pages a day

        rows = self._monthly_pages()

        self.assertEqual(rows["2023-03"]["pages"], 20 + 80 * 3)  # Mar 29-31
        self.assertEqual(rows["2023-04"]["pages"], 80 * 2)  # Apr 1-2

    def test_monthly_pages_same_day_reads_share_the_gap(self):
        a = self._make_book("A", date(2023, 1, 1), 100, number_of_pages=20)
        self._add_review(a, date(2023, 5, 1))
        b = self._make_book("B", date(2023, 1, 1), 100, number_of_pages=200)
        c = self._make_book("C", date(2023, 1, 1), 200, number_of_pages=200)
        self._add_review(b, date(2023, 5, 3))
        self._add_review(c, date(2023, 5, 3))  # together 400 pages over 2 days

        self.assertEqual(self._monthly_pages()["2023-05"]["pages"], 20 + 400)

    def test_monthly_pages_lists_every_month_up_to_today_and_skips_other_years(self):
        a = self._make_book("A", date(2022, 1, 1), 100, number_of_pages=100)
        self._add_review(a, date(2023, 1, 3))  # spills into December 2022

        rows = self._monthly_pages(start_year=2023)

        self.assertEqual(sorted(rows), [f"2023-{m:02d}" for m in range(1, 13)])
        self.assertEqual(rows["2023-01"]["pages"], 60)  # Jan 1-3 of 5 days
        self.assertEqual(rows["2023-12"]["pages"], 0)

    def test_monthly_pages_include_books_never_purchased(self):
        borrowed = self._make_book("Borrowed", number_of_pages=20)  # no purchase date
        self._add_review(borrowed, date(2023, 3, 1))

        row = self._monthly_pages()["2023-03"]

        self.assertEqual((row["pages"], row["books"]), (20, 1))
        self.assertEqual(row["items"], [{"id": borrowed.pk, "title": "Borrowed", "pages": 20}])

    def test_monthly_pages_include_unreviewed_works_and_skip_pageless_books(self):
        from library.models import Work

        book = self._make_book("A", date(2023, 1, 1), 100)
        Work.objects.create(book=book, title="W", number_of_pages=40, read=True, date_read=date(2023, 2, 10))
        no_pages = self._make_book("B", date(2023, 1, 1), 100)
        self._add_review(no_pages, date(2023, 2, 12))

        rows = self._monthly_pages()

        self.assertEqual(rows["2023-02"]["pages"], 40)
        self.assertEqual(rows["2023-02"]["books"], 0)

    def test_work_pages_count_only_for_unreviewed_owned_books(self):
        from datetime import date

        from library.services.library_stats import (
            get_library_summary,
            get_yearly_reading_stats,
        )

        unreviewed = self._make_book(
            "Collection", purchase_date=date(2023, 1, 1), purchase_price=100, number_of_pages=300
        )
        unreviewed.works.create(title="A", read=True, number_of_pages=40, date_read=date(2024, 3, 1))
        unreviewed.works.create(title="B", read=True, number_of_pages=10)  # no date_read
        unreviewed.works.create(title="C", read=False, number_of_pages=99)  # unread

        reviewed = self._make_book(
            "Reviewed", purchase_date=date(2023, 1, 1), purchase_price=100, number_of_pages=200
        )
        reviewed.works.create(title="D", read=True, number_of_pages=77, date_read=date(2024, 5, 1))
        self._add_review(reviewed, date(2024, 6, 1))

        unowned = self._make_book("Unowned", number_of_pages=100)
        unowned.works.create(title="E", read=True, number_of_pages=55, date_read=date(2024, 5, 1))

        summary = get_library_summary()
        self.assertEqual(summary.read_pages, 200 + 40 + 10)  # review + works A, B
        self.assertEqual(summary.read_count, 1)

        self.assertEqual(
            get_yearly_reading_stats(),
            [
                {
                    "year": 2024, "books": 1, "pages": 200 + 40, "book_ids": [reviewed.pk],  # review + work A
                    # ... plus work E of the book that was never purchased
                    "all_books": 1, "all_pages": 200 + 40 + 55, "all_book_ids": [reviewed.pk],
                },
            ],
        )

    def test_yearly_stats_year_with_only_work_pages(self):
        from datetime import date

        from library.services.library_stats import get_yearly_reading_stats

        book = self._make_book(
            "Collection", purchase_date=date(2023, 1, 1), purchase_price=100, number_of_pages=300
        )
        book.works.create(title="A", read=True, number_of_pages=25, date_read=date(2022, 2, 2))

        self.assertEqual(
            get_yearly_reading_stats(), [{"year": 2022, "books": 0, "pages": 25, "book_ids": [],
              "all_books": 0, "all_pages": 25, "all_book_ids": []}]
        )

    def test_get_library_summary_empty_library(self):
        from library.services.library_stats import get_library_summary

        summary = get_library_summary()

        self.assertEqual(summary.total_cost, 0)
        self.assertEqual(summary.size, 0)
        self.assertEqual(summary.read_count, 0)
        self.assertEqual(summary.read_percent_books, 0.0)
        self.assertEqual(summary.total_pages, 0)
        self.assertEqual(summary.read_pages, 0)
        self.assertEqual(summary.read_percent_pages, 0.0)

    def test_get_library_summary(self):
        from datetime import date

        from library.services.library_stats import get_library_summary

        # Owned, read, has pages.
        read_book = self._make_book(
            "Read Book", purchase_date=date(2023, 1, 1), purchase_price=1000, number_of_pages=300
        )
        self._add_review(read_book, date(2023, 6, 1))
        self._add_review(read_book, date(2024, 6, 1))  # re-read

        # Owned, unread, has pages.
        unread_book = self._make_book(
            "Unread Book", purchase_date=date(2023, 1, 1), purchase_price=500, number_of_pages=200
        )

        # Owned, read, no page count.
        no_pages_book = self._make_book(
            "No Pages Book", purchase_date=date(2023, 1, 1), purchase_price=750
        )
        self._add_review(no_pages_book, date(2023, 7, 1))

        # Not owned (no purchase_date): should be excluded entirely.
        unowned_book = self._make_book("Unowned Book", number_of_pages=100)
        self._add_review(unowned_book, date(2023, 8, 1))

        summary = get_library_summary()

        self.assertEqual(summary.total_cost, 22.5)  # (1000 + 500 + 750) / 100
        self.assertEqual(summary.size, 3)
        self.assertEqual(summary.read_count, 2)  # read_book, no_pages_book (distinct)
        self.assertAlmostEqual(summary.read_percent_books, 2 / 3 * 100)
        self.assertEqual(summary.total_pages, 500)  # 300 + 200 (no_pages_book contributes 0)
        self.assertEqual(summary.read_pages, 300)  # only read_book has pages
        self.assertAlmostEqual(summary.read_percent_pages, 300 / 500 * 100)

    def test_get_yearly_reading_stats_empty(self):
        from library.services.library_stats import get_yearly_reading_stats

        self.assertEqual(get_yearly_reading_stats(), [])

    def test_get_yearly_reading_stats(self):
        from datetime import date

        from library.services.library_stats import get_yearly_reading_stats

        book_a = self._make_book(
            "Book A", purchase_date=date(2022, 1, 1), purchase_price=100, number_of_pages=200
        )
        book_b = self._make_book(
            "Book B", purchase_date=date(2022, 1, 1), purchase_price=100, number_of_pages=100
        )
        unowned_book = self._make_book("Unowned", number_of_pages=9999)

        # Two reads of book_a in 2023 (re-read), one read of book_b in 2023.
        self._add_review(book_a, date(2023, 3, 1))
        self._add_review(book_a, date(2023, 11, 1))
        self._add_review(book_b, date(2023, 5, 1))

        # One read in 2024.
        self._add_review(book_b, date(2024, 1, 1))

        # Review of an unowned book: must be excluded.
        self._add_review(unowned_book, date(2023, 6, 1))

        stats = get_yearly_reading_stats()

        self.assertEqual(
            stats,
            [
                # 200 + 200 + 100; the re-read counts twice but links to book A once
                {
                    "year": 2023, "books": 3, "pages": 500, "book_ids": sorted([book_a.pk, book_b.pk]),
                    # the review of the book that was never purchased counts in the totals
                    "all_books": 4, "all_pages": 500 + 9999,
                    "all_book_ids": sorted([book_a.pk, book_b.pk, unowned_book.pk]),
                },
                {"year": 2024, "books": 1, "pages": 100, "book_ids": [book_b.pk],
                 "all_books": 1, "all_pages": 100, "all_book_ids": [book_b.pk]},
            ],
        )

    def test_get_yearly_purchase_stats_empty(self):
        from library.services.library_stats import get_yearly_purchase_stats

        self.assertEqual(get_yearly_purchase_stats(), [])

    def test_get_yearly_purchase_stats(self):
        from datetime import date

        from library.services.library_stats import get_yearly_purchase_stats

        a = self._make_book(
            "Book A", purchase_date=date(2022, 3, 1), purchase_price=100,
            sale_date=date(2023, 2, 1), sale_price=50,
        )
        b = self._make_book("Book B", purchase_date=date(2022, 6, 1), purchase_price=100)
        c = self._make_book("Book C", purchase_date=date(2023, 1, 1), purchase_price=100)
        self._make_book("Not Owned")  # excluded: no purchase_date

        stats = get_yearly_purchase_stats()

        self.assertEqual(
            stats,
            [
                {"year": 2022, "books": 2, "book_ids": [a.pk, b.pk], "sold": 0, "sold_book_ids": []},
                {"year": 2023, "books": 1, "book_ids": [c.pk], "sold": 1, "sold_book_ids": [a.pk]},
            ],
        )

    def test_get_completion_projection_empty_library(self):
        from library.services.library_stats import get_completion_projection

        projection = get_completion_projection()

        self.assertEqual(projection.size, 0)
        self.assertEqual(projection.read_count, 0)
        self.assertIsNone(projection.projected_date)
        self.assertEqual(projection.history, [])
        self.assertEqual(projection.projection, [])

    def test_get_completion_projection_not_enough_data(self):
        from datetime import date

        from library.services.library_stats import get_completion_projection

        book = self._make_book("Book A", purchase_date=date(2023, 1, 1), purchase_price=100)
        self._add_review(book, date(2023, 6, 1))
        self._make_book("Book B", purchase_date=date(2023, 1, 1), purchase_price=100)

        projection = get_completion_projection()

        # Only one "first read" data point: can't fit a line.
        self.assertEqual(projection.read_count, 1)
        self.assertIsNone(projection.projected_date)
        self.assertEqual(projection.projection, [])

    def test_get_completion_projection_steady_pace(self):
        from datetime import date, timedelta

        from library.services.library_stats import get_completion_projection

        # 4 owned books, read one every 100 days starting 2023-01-01, all
        # within the one-year window ending on `today` below.
        books = [
            self._make_book(f"Book {i}", purchase_date=date(2023, 1, 1), purchase_price=100)
            for i in range(4)
        ]
        self._add_review(books[0], date(2023, 1, 1))
        self._add_review(books[1], date(2023, 4, 11))  # +100 days
        # Re-read of books[1]: must not shift its first-read date.
        self._add_review(books[1], date(2023, 5, 1))

        projection = get_completion_projection(today=date(2023, 4, 11))

        self.assertEqual(projection.size, 4)
        self.assertEqual(projection.read_count, 2)
        self.assertAlmostEqual(projection.rate_per_year, 365.25 / 100, places=4)
        self.assertIsNotNone(projection.projected_date)
        # 2 books remaining at 1 book/100 days from the last first-read date.
        self.assertEqual(projection.projected_date, date(2023, 4, 11) + timedelta(days=200))
        self.assertEqual(projection.projection[0]["count"], 2)
        self.assertEqual(projection.projection[-1]["count"], 4)

    def test_get_completion_projection_ignores_reads_older_than_a_year(self):
        from datetime import date

        from library.services.library_stats import get_completion_projection

        # 6 owned books: 5 read (so there's still 1 remaining to project
        # towards), 1 left unread.
        books = [
            self._make_book(f"Book {i}", purchase_date=date(2020, 1, 1), purchase_price=100)
            for i in range(6)
        ]
        # Fast old pace, more than a year before `today`: must be excluded
        # from the rate calculation.
        self._add_review(books[0], date(2020, 1, 1))
        self._add_review(books[1], date(2020, 1, 2))
        self._add_review(books[2], date(2020, 1, 3))
        # Slow recent pace, within the last year: this is what should drive
        # the projection.
        self._add_review(books[3], date(2023, 1, 1))
        self._add_review(books[4], date(2023, 7, 1))  # +181 days

        projection = get_completion_projection(today=date(2023, 7, 1))

        self.assertEqual(projection.read_count, 5)
        # Rate reflects only the two recent, 181-days-apart reads.
        self.assertAlmostEqual(projection.rate_per_year, 365.25 / 181, places=4)

    def test_get_completion_projection_no_recent_activity(self):
        from datetime import date

        from library.services.library_stats import get_completion_projection

        books = [
            self._make_book(f"Book {i}", purchase_date=date(2020, 1, 1), purchase_price=100)
            for i in range(3)
        ]
        self._add_review(books[0], date(2020, 1, 1))
        self._add_review(books[1], date(2020, 2, 1))

        # `today` is more than a year after any read: no recent pace to
        # extrapolate from, even though there's reading history overall.
        projection = get_completion_projection(today=date(2023, 1, 1))

        self.assertEqual(projection.read_count, 2)
        self.assertIsNone(projection.projected_date)
        self.assertEqual(projection.projection, [])

    def test_get_completion_projection_already_finished(self):
        from datetime import date

        from library.services.library_stats import get_completion_projection

        book = self._make_book("Book A", purchase_date=date(2023, 1, 1), purchase_price=100)
        self._add_review(book, date(2023, 6, 1))
        self._add_review(book, date(2023, 7, 1))  # re-read, same book

        projection = get_completion_projection()

        self.assertEqual(projection.size, 1)
        self.assertEqual(projection.read_count, 1)
        # Only one distinct first-read point: not enough to fit a trend line,
        # but the whole (1-book) library is already read.
        self.assertEqual(projection.projected_date, date(2023, 6, 1))

    def test_get_projected_finish_history_empty(self):
        from library.services.library_stats import get_projected_finish_history

        self.assertEqual(get_projected_finish_history(), [])

    def test_get_projected_finish_history_uses_only_data_known_at_the_time(self):
        from datetime import date

        from library.services.library_stats import get_projected_finish_history

        # 2 books owned and read 100 days apart, then 4 more bought in March.
        early = [
            self._make_book(f"Early {i}", purchase_date=date(2023, 1, 1), purchase_price=100)
            for i in range(2)
        ]
        for i in range(4):
            self._make_book(f"Late {i}", purchase_date=date(2023, 3, 1), purchase_price=100)
        self._add_review(early[0], date(2023, 1, 1))
        self._add_review(early[1], date(2023, 1, 21))

        history = get_projected_finish_history(today=date(2023, 3, 31))
        by_date = {h["date"]: h["projected"] for h in history}

        # End of January: library of 2 is fully read at that point.
        self.assertEqual(by_date["2023-01-31"], "2023-01-31")
        # End of February: still only 2 owned, still finished.
        self.assertEqual(by_date["2023-02-28"], "2023-02-28")
        # After the purchase, 4 books remain at 1 book / 20 days.
        self.assertEqual(by_date["2023-03-31"], "2023-04-11")


    def test_monthly_backlog_flow(self):
        from datetime import date

        from library.services.library_stats import get_monthly_backlog_flow

        a = self._make_book("A", purchase_date=date(2021, 12, 1), purchase_price=100)
        b = self._make_book("B", purchase_date=date(2022, 1, 5), purchase_price=100)
        c = self._make_book("C", purchase_date=date(2022, 1, 20), purchase_price=100)
        self._add_review(a, date(2022, 2, 3))
        self._add_review(a, date(2022, 2, 20))  # re-read, not counted again
        self._add_review(b, date(2022, 2, 10))

        self.assertEqual(
            get_monthly_backlog_flow(2022),
            [
                {"month": "2022-01-01", "bought": 2, "read": 0, "sold": 0, "net": 2,
                 "book_ids": sorted([b.pk, c.pk])},
                {"month": "2022-02-01", "bought": 0, "read": 2, "sold": 0, "net": -2,
                 "book_ids": sorted([a.pk, b.pk])},
            ],
        )

    def test_median_shelf_days_and_unread_value(self):
        from datetime import date

        from library.services.library_stats import (
            get_library_summary,
            get_median_shelf_days,
        )

        a = self._make_book("A", date(2023, 1, 1), 500)
        b = self._make_book("B", date(2023, 1, 1), 100)
        c = self._make_book("C", date(2023, 6, 1), 100)
        self._make_book("Unread", date(2022, 1, 1), 250)
        self._add_review(a, date(2023, 1, 11))  # 10 days
        self._add_review(a, date(2024, 1, 1))  # re-read, ignored
        self._add_review(b, date(2024, 1, 1))  # 365 days
        self._add_review(c, date(2023, 5, 1))  # read before purchase: excluded

        self.assertEqual(get_median_shelf_days(), round((10 + 365) / 2))
        self.assertEqual(get_library_summary().unread_value, 2.5)


class TestWorks(TestCase):
    def _book(self):
        from library.models import Book

        book = Book(title="Stories", author="Someone", language_code="en", description="",
                    number_of_pages=100)
        book.save()
        return book

    def test_derive_page_counts(self):
        from library.services.works_researcher import FoundWork, derive_page_counts

        found = [
            FoundWork(title="A", start_page=1),
            FoundWork(title="B", start_page=31),
            FoundWork(title="C", start_page=61),
        ]
        counts = [c.number_of_pages for c in derive_page_counts(found, 100)]
        self.assertEqual(counts, [30, 30, 40])

    def test_derive_page_counts_invalid(self):
        from library.services.works_researcher import FoundWork, derive_page_counts

        found = [
            FoundWork(title="A", start_page=50),
            FoundWork(title="B", start_page=10),  # not increasing
            FoundWork(title="C", start_page=None),
        ]
        counts = [c.number_of_pages for c in derive_page_counts(found, 100)]
        self.assertEqual(counts, [None, None, None])

    def test_toggle_read_sets_and_clears_date(self):
        from datetime import date

        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        work = self._book().works.create(title="A")

        self.client.patch(f"/library/works/{work.pk}/toggle-read")
        work.refresh_from_db()
        self.assertTrue(work.read)
        self.assertEqual(work.date_read, date.today())

        self.client.patch(f"/library/works/{work.pk}/toggle-read")
        work.refresh_from_db()
        self.assertFalse(work.read)
        self.assertIsNone(work.date_read)

    def _login(self):
        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")

    def test_scan_works_returns_candidates(self):
        from unittest import mock

        from library.services.works_researcher import (
            FoundWork,
            WorksResult,
            scan_works,
        )

        output = WorksResult(
            works=[FoundWork(title="A", start_page=1), FoundWork(title="B", start_page=31)]
        )
        with mock.patch(
            "library.services.works_researcher.Runner.run_sync",
            return_value=mock.Mock(final_output=output),
        ):
            candidates, error = scan_works(self._book(), [(b"x", "image/png")])
        self.assertIsNone(error)
        self.assertEqual([c.number_of_pages for c in candidates], [30, 70])

    def test_scan_works_failure_returns_error(self):
        from unittest import mock

        from library.services.works_researcher import scan_works

        with mock.patch(
            "library.services.works_researcher.Runner.run_sync", side_effect=RuntimeError
        ):
            candidates, error = scan_works(self._book(), [(b"x", "image/png")])
        self.assertEqual(candidates, [])
        self.assertTrue(error)

    def test_works_scan_view_validates_photos(self):
        from unittest import mock

        from django.core.files.uploadedfile import SimpleUploadedFile

        self._login()
        url = f"/library/books/{self._book().pk}/works/scan"
        with mock.patch("library.views.scan_works") as scan:
            response = self.client.post(url)
            self.assertContains(response, "Choose between 1 and")
            response = self.client.post(
                url, {"photos": SimpleUploadedFile("a.txt", b"x", "text/plain")}
            )
            self.assertContains(response, "Only images")
            scan.assert_not_called()

    def test_works_import_updates_pages_of_existing_work(self):
        from datetime import date

        self._login()
        book = self._book()
        old = book.works.create(
            title="Old", read=True, date_read=date(2024, 1, 2), number_of_pages=5
        )
        response = self.client.post(
            f"/library/books/{book.pk}/works/import",
            {
                "selected": ["0", "1"],
                "title": ["old", "New"],
                "pages": ["15", ""],
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        old.refresh_from_db()
        self.assertEqual(old.number_of_pages, 15)
        self.assertTrue(old.read)
        self.assertEqual(old.date_read, date(2024, 1, 2))
        self.assertIsNone(book.works.get(title="New").number_of_pages)

    def test_works_import_orders_by_contents(self):
        self._login()
        book = self._book()
        book.works.create(title="Second")
        book.works.create(title="Extra")
        self.client.post(
            f"/library/books/{book.pk}/works/import",
            {
                "selected": ["0", "1", "2"],
                "title": ["First", "Second", "Third"],
                "pages": ["", "", ""],
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(
            [w.title for w in book.works.all()], ["First", "Second", "Third", "Extra"]
        )

    def test_update_date_read(self):
        from datetime import date

        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        work = self._book().works.create(title="A")
        url = f"/library/works/{work.pk}/date-read"

        self.client.patch(url, "date_read=2024-03-05")
        work.refresh_from_db()
        self.assertTrue(work.read)
        self.assertEqual(work.date_read, date(2024, 3, 5))

        self.assertEqual(self.client.patch(url, "date_read=nope").status_code, 400)

        self.client.patch(url, "date_read=")
        work.refresh_from_db()
        self.assertFalse(work.read)
        self.assertIsNone(work.date_read)

    def test_book_page_shows_works_pages_percent(self):
        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        book = self._book()  # 100 pages
        book.works.create(title="A", read=True, number_of_pages=25)
        book.works.create(title="B", read=False, number_of_pages=50)

        response = self.client.get(reverse("library:book_detail", args=(book.pk,)))
        self.assertContains(response, "25 / 100 pages read (25%)")

    def test_book_page_hides_works_pages_without_page_counts(self):
        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        book = self._book()
        book.works.create(title="A", read=True)

        response = self.client.get(reverse("library:book_detail", args=(book.pk,)))
        self.assertNotContains(response, "pages read (")


class TestBookSelling(TestCase):
    _make_book = TestLibraryStats._make_book
    _add_review = TestLibraryStats._add_review

    def test_sold_book_is_not_owned_and_has_sold_event(self):
        from library.services.book_events import BookSoldEvent, get_book_events

        book = self._make_book(
            "A", date(2023, 1, 1), 1000, sale_date=date(2023, 6, 1), sale_price=400
        )

        self.assertFalse(book.is_owned())
        self.assertTrue(book.is_sold())
        sold = [e for e in get_book_events(book) if isinstance(e, BookSoldEvent)]
        self.assertEqual(len(sold), 1)
        self.assertEqual(sold[0].sale_price, 400)

    def test_form_sale_validation(self):
        from library.forms import BookForm

        def errors(**data):
            form = BookForm(data)
            form.is_valid()
            return form.non_field_errors()

        self.assertFalse(errors(purchase_date="2023-01-01", purchase_price=1))
        self.assertTrue(errors(purchase_date="2023-01-01", sale_price=5))
        self.assertTrue(errors(sale_date="2023-02-01", sale_price=5))
        self.assertTrue(
            errors(purchase_date="2023-03-01", sale_date="2023-02-01", sale_price=5)
        )
        self.assertFalse(
            errors(purchase_date="2023-01-01", sale_date="2023-02-01", sale_price=5)
        )

    def test_sold_filter_and_own_filter(self):
        from library.models import Book

        kept = self._make_book("Kept", date(2023, 1, 1), 100)
        sold = self._make_book(
            "Sold", date(2023, 1, 1), 100, sale_date=date(2023, 2, 1), sale_price=50
        )

        own = Book.objects.search("#own")
        self.assertEqual(list(own), [kept])
        self.assertEqual(list(Book.objects.search("#sold")), [sold])

    def test_search_honours_filters_chained_before_it(self):
        from library.models import Book

        kept = self._make_book("Kept", date(2023, 1, 1), 100)
        sold = self._make_book(
            "Sold", date(2023, 1, 1), 100, sale_date=date(2023, 2, 1), sale_price=50
        )
        unowned = self._make_book("Unowned", None, None)

        self.assertEqual(list(Book.objects.owned().search("")), [kept])
        self.assertEqual(list(Book.objects.sold().search("")), [sold])
        self.assertEqual(
            list(Book.objects.filter(title="Unowned").search("")), [unowned]
        )
        found = Book.objects.owned().search("")
        self.assertTrue(hasattr(found.get(), "avg_rating"))

    def test_search_stats_not_inflated_by_reviews_and_works(self):
        from library.models import Book, Work

        book = self._make_book("Many", date(2023, 1, 1), 100)
        for title in ("w1", "w2"):
            Work.objects.create(book=book, title=title)
        self._add_review(book, date(2023, 2, 1), 5)
        self._add_review(book, date(2023, 3, 1), 4)
        self._add_review(book, date(2023, 4, 1), 3)
        self._make_book("Bare", date(2023, 1, 1), 100)

        found = {b.title: b for b in Book.objects.search("")}
        self.assertEqual(found["Many"].works_count, 2)
        self.assertEqual(found["Many"].avg_rating, 4)
        self.assertEqual(found["Many"].latest_read, date(2023, 4, 1))
        self.assertEqual(found["Bare"].works_count, 0)
        self.assertIsNone(found["Bare"].avg_rating)
        self.assertIsNone(found["Bare"].latest_read)
        self.assertEqual(list(Book.objects.search("#works")), [book])
        self.assertEqual(list(Book.objects.search("#4s")), [book])

    def test_summary_counts_sold_books_as_read_but_not_owned(self):
        from library.services.library_stats import get_library_summary

        read_sold = self._make_book(
            "ReadSold", date(2023, 1, 1), 1000, 100,
            sale_date=date(2023, 3, 1), sale_price=400,
        )
        self._add_review(read_sold, date(2023, 2, 1))
        self._make_book(
            "UnreadSold", date(2023, 1, 1), 500, 100,
            sale_date=date(2023, 3, 1), sale_price=100,
        )
        kept = self._make_book("Kept", date(2023, 1, 1), 300, 100)
        self._add_review(kept, date(2023, 2, 2))
        self._make_book("UnreadKept", date(2023, 1, 1), 200, 100)

        summary = get_library_summary()

        self.assertEqual(summary.size, 2)
        self.assertEqual(summary.read_count, 2)
        self.assertAlmostEqual(summary.total_cost, (2000 - 500) / 100)
        self.assertAlmostEqual(summary.unread_value, 2.0)
        self.assertEqual(summary.sold_count, 2)
        self.assertAlmostEqual(summary.sale_proceeds, 5.0)
        self.assertAlmostEqual(summary.read_percent_books, 50.0)

    def test_completion_projection_ignores_sold_unread_books(self):
        from library.services.library_stats import get_completion_projection

        a = self._make_book("A", date(2023, 1, 1), 100)
        b = self._make_book("B", date(2023, 1, 1), 100)
        self._make_book(
            "Gone", date(2023, 1, 1), 100, sale_date=date(2023, 2, 1), sale_price=10
        )
        self._add_review(a, date(2023, 3, 1))
        self._add_review(b, date(2023, 4, 1))

        projection = get_completion_projection(today=date(2023, 5, 1))

        self.assertEqual(projection.size, 2)
        self.assertEqual(projection.read_count, 2)
        self.assertEqual(projection.projected_date, date(2023, 4, 1))

    def test_finish_history_drops_sold_unread_from_sale_date(self):
        from library.services.library_stats import get_projected_finish_history

        a = self._make_book("A", date(2023, 1, 1), 100)
        self._make_book(
            "Gone", date(2023, 1, 1), 100, sale_date=date(2023, 2, 15), sale_price=10
        )
        self._add_review(a, date(2023, 1, 20))

        by_date = {
            r["date"]: r
            for r in get_projected_finish_history(today=date(2023, 3, 10))
        }
        # Jan 31: "Gone" is still on the shelf, unread -> not finished yet.
        self.assertNotEqual(by_date["2023-01-31"]["projected"], "2023-01-31")
        # Feb 28: sold, nothing unread left.
        self.assertEqual(by_date["2023-02-28"]["projected"], "2023-02-28")

    def test_monthly_backlog_flow_counts_unread_sale_once(self):
        from library.services.library_stats import get_monthly_backlog_flow

        self._make_book(
            "A", date(2022, 1, 5), 100, sale_date=date(2022, 2, 1), sale_price=10
        )
        b = self._make_book(
            "B", date(2022, 1, 5), 100, sale_date=date(2022, 3, 1), sale_price=10
        )
        self._add_review(b, date(2022, 2, 10))  # read, then sold: leaves by read

        rows = {r["month"]: r for r in get_monthly_backlog_flow(2022)}
        self.assertEqual(rows["2022-02-01"]["sold"], 1)
        self.assertEqual(rows["2022-02-01"]["read"], 1)
        self.assertNotIn("2022-03-01", rows)
        self.assertEqual(rows["2022-02-01"]["net"], -2)

    def test_monthly_spend_sums_purchases_and_ignores_sales(self):
        from library.services.library_stats import get_monthly_spend

        self._make_book("A", date(2022, 1, 5), 1000)
        self._make_book(
            "B", date(2022, 1, 20), 550, sale_date=date(2022, 2, 1), sale_price=300
        )
        self._make_book("C", date(2022, 3, 2), 200)

        self.assertEqual(
            get_monthly_spend(),
            [
                {"month": "2022-01-01", "spend": 15.5},
                {"month": "2022-03-01", "spend": 2.0},
            ],
        )

    def test_cost_graph_subtracts_sales(self):
        from datetime import datetime, timedelta

        from django.contrib.auth.models import User

        today = datetime.today().date()
        d = lambda days: today - timedelta(days=days)

        read_sold = self._make_book(
            "ReadSold", d(30), 1000, sale_date=d(5), sale_price=400
        )
        self._add_review(read_sold, d(10))
        self._make_book("UnreadSold", d(30), 500, sale_date=d(5), sale_price=100)
        self._make_book("Kept", d(30), 300)

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        response = self.client.get(reverse("library:library_cost_graph"))
        self.assertEqual(response.status_code, 200)

        books = response.context["books_chart_data"]
        self.assertEqual(books[-1]["count"], 1)
        self.assertAlmostEqual(books[-1]["total_cost"], 3.0)
        self.assertEqual(response.context["unread_chart_data"][-1]["count"], 1)
        self.assertEqual(response.context["read_chart_data"][-1]["count"], 1)

    def test_summary_pages_ignore_read_works_of_sold_books(self):
        from library.services.library_stats import get_library_summary

        kept = self._make_book("Kept", date(2023, 1, 1), 100, 100)
        sold = self._make_book(
            "Sold", date(2023, 1, 1), 100, 100,
            sale_date=date(2023, 3, 1), sale_price=10,
        )
        kept.works.create(title="K", read=True, number_of_pages=20)
        sold.works.create(title="S", read=True, number_of_pages=80)

        summary = get_library_summary()

        self.assertEqual(summary.total_pages, 100)
        self.assertEqual(summary.read_pages, 20)
        self.assertAlmostEqual(summary.read_percent_pages, 20.0)

    def test_library_timeline(self):
        from library.services.library_stats import get_library_timeline

        # Read and sold on the same day: counts as read, leaves unread once.
        a = self._make_book(
            "A", date(2023, 1, 1), 1000, sale_date=date(2023, 3, 1), sale_price=400
        )
        self._add_review(a, date(2023, 3, 1))
        self._add_review(a, date(2023, 4, 1))  # re-read: unread must not drop again
        self._make_book(
            "B", date(2023, 1, 1), 500, sale_date=date(2023, 2, 1), sale_price=100
        )
        c = self._make_book("C", date(2023, 2, 1), 300)
        self._add_review(c, date(2023, 5, 1))
        self._make_book("D", date(2023, 2, 1), 200)

        timeline = get_library_timeline()

        self.assertEqual(
            [(r["date"], r["count"]) for r in timeline.purchases],
            [
                ("2023-01-01", 1), ("2023-01-01", 2),
                ("2023-02-01", 3), ("2023-02-01", 4),
                ("2023-02-01", 3),  # B sold
                ("2023-03-01", 2),  # A sold
            ],
        )
        self.assertAlmostEqual(timeline.purchases[-1]["total_cost"], 3.0 + 2.0)
        self.assertEqual(
            [(r["date"], r["count"]) for r in timeline.read],
            [("2023-03-01", 1), ("2023-04-01", 2), ("2023-05-01", 3)],
        )
        # A leaves unread by its first read (not again on sale or re-read),
        # B by its sale, C by its read; D stays.
        self.assertEqual(timeline.unread[-1]["count"], 1)
        self.assertEqual(
            sum(1 for p, q in zip(timeline.unread, timeline.unread[1:])
                if q["count"] < p["count"]),
            3,
        )


class TestBookEditView(TestCase):
    """Characterisation tests for book_edit: they pin the behaviour of the
    view (and of applying the form to the model), independent of how the
    cleaned data is assigned."""

    FORM_FIELDS = [
        "isbn", "title", "description", "author", "publisher", "publish_year",
        "first_publish_year", "language_code", "number_of_pages", "goodreads_id",
        "image_link", "purchase_date", "purchase_price", "sale_date", "sale_price",
    ]

    def setUp(self):
        from django.contrib.auth import get_user_model
        from library.models import Book, List, Review

        patchers = [
            patch("library.views.refresh_cover"),
            patch("library.views.refresh_embedding"),
        ]
        self.refresh_cover, self.embed = [p.start() for p in patchers]
        for p in patchers:
            self.addCleanup(p.stop)

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.book = Book(
            isbn="9780000000001", title="Old title", author="Old Author",
            description="Old description", publisher="Old Pub", publish_year=2001,
            first_publish_year=1999, language_code="en", number_of_pages=100,
            goodreads_id="42", image_link="https://example.com/old.jpg",
            image_border_color="aabbcc", purchase_date=date(2023, 1, 1),
            purchase_price=1000, sale_date=date(2023, 6, 1), sale_price=400,
        )
        self.book.save()
        self.other = Book(title="Other", author="Someone", description="")
        self.other.save()

        Review.objects.create(book=self.book, date_read=date(2023, 2, 1), rating=4)
        self.book.works.create(title="A work")
        self.list = List.objects.create(name="Shelf")
        self.list.books.add(self.book)
        self.url = reverse("library:book_edit", args=(self.book.pk,))

    def _data(self, **overrides):
        """Full form payload mirroring the book's current values."""
        data = {name: getattr(self.book, name) for name in self.FORM_FIELDS}
        data.update(overrides)
        return {
            k: ("" if v is None else v.isoformat() if isinstance(v, date) else v)
            for k, v in data.items()
        }

    def _post(self, **overrides):
        return self.client.post(self.url, self._data(**overrides))

    def _reload(self):
        from library.models import Book

        return Book.objects.get(pk=self.book.pk)

    def _snapshot(self, book):
        return {name: getattr(book, name) for name in self.FORM_FIELDS + ["image_border_color"]}

    # -- access -------------------------------------------------------------

    def test_login_required(self):
        from django.test import Client

        self.assertEqual(Client().get(self.url).status_code, 302)
        self.assertEqual(Client().post(self.url, self._data()).status_code, 302)
        self.assertEqual(self._reload().title, "Old title")

    def test_unknown_book_is_404(self):
        url = reverse("library:book_edit", args=(999999,))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, self._data()).status_code, 404)

    # -- GET ----------------------------------------------------------------

    def test_get_prefills_every_field(self):
        html = self.client.get(self.url).content.decode()

        for needle in [
            "Old title", "Old Author", "Old description", "Old Pub", "9780000000001",
            'value="2001"', 'value="1999"', 'value="en"', 'value="100"', 'value="42"',
            "https://example.com/old.jpg", 'value="2023-01-01"', 'value="1000"',
            'value="2023-06-01"', 'value="400"',
        ]:
            self.assertIn(needle, html)

    # -- POST: happy path ---------------------------------------------------

    def test_post_updates_every_field_and_redirects(self):
        new = dict(
            isbn="9781111111111", title="New title", description="New description",
            author="New Author", publisher="New Pub", publish_year=2020,
            first_publish_year=2010, language_code="ru", number_of_pages=250,
            goodreads_id="99", image_link="https://example.com/new.jpg",
            purchase_date=date(2022, 2, 2), purchase_price=1500,
            sale_date=date(2022, 9, 9), sale_price=700,
        )

        response = self._post(**new)

        self.assertRedirects(
            response, reverse("library:book_detail", args=(self.book.pk,)),
            fetch_redirect_response=False,
        )
        saved = self._reload()
        for name, value in new.items():
            self.assertEqual(getattr(saved, name), value, name)

    def test_post_keeps_identity_and_related_data(self):
        from library.models import Book

        before_updated = self._reload().updated_at
        before_other = self._snapshot(Book.objects.get(pk=self.other.pk))

        self._post(title="Changed")

        saved = self._reload()
        self.assertEqual(saved.pk, self.book.pk)
        self.assertGreater(saved.updated_at, before_updated)
        self.assertEqual(saved.reviews.count(), 1)
        self.assertEqual(saved.works.count(), 1)
        self.assertEqual(list(self.list.books.all()), [saved])
        self.assertEqual(Book.objects.count(), 2)
        self.assertEqual(self._snapshot(Book.objects.get(pk=self.other.pk)), before_other)

    def test_post_strips_dashes_from_isbn(self):
        self._post(isbn=" 978-0-11-111111-1 ")
        self.assertEqual(self._reload().isbn, "9780111111111")

    def test_post_ignores_fields_that_are_not_part_of_the_form(self):
        from library.models import Book

        data = self._data(title="Changed")
        data.update(
            {"id": "999999", "pk": "999999", "image_border_color": "ffffff",
             "updated_at": "2001-01-01", "bogus": "x"}
        )

        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, 302)
        saved = self._reload()
        self.assertEqual(saved.title, "Changed")
        self.assertEqual(saved.image_border_color, "aabbcc")
        self.assertFalse(Book.objects.filter(pk=999999).exists())
        self.assertFalse(hasattr(saved, "bogus"))

    # -- POST: clearing values ----------------------------------------------

    def test_blank_optional_fields_are_cleared(self):
        self._post(
            publish_year="", first_publish_year="", number_of_pages="",
            purchase_price="", purchase_date="", sale_date="", sale_price="",
            goodreads_id="", isbn="",
        )

        saved = self._reload()
        for name in [
            "publish_year", "first_publish_year", "number_of_pages",
            "purchase_price", "purchase_date", "sale_date", "sale_price",
        ]:
            self.assertIsNone(getattr(saved, name), name)
        self.assertEqual((saved.goodreads_id, saved.isbn), ("", ""))

    def test_clearing_sale_fields_makes_book_owned_again(self):
        self.assertFalse(self.book.is_owned())

        self._post(sale_date="", sale_price="")

        saved = self._reload()
        self.assertTrue(saved.is_owned())
        self.assertFalse(saved.is_sold())

    def test_setting_sale_fields_sells_the_book(self):
        self._post(sale_date="", sale_price="")
        self._post(sale_date="2024-01-01", sale_price=250)

        saved = self._reload()
        self.assertTrue(saved.is_sold())
        self.assertEqual((saved.sale_date, saved.sale_price), (date(2024, 1, 1), 250))

    # -- POST: invalid input leaves the book untouched ----------------------

    def test_invalid_post_changes_nothing_and_rerenders_with_errors(self):
        before = self._snapshot(self._reload())

        for bad in [
            {"number_of_pages": 0},          # below min_value
            {"purchase_price": -5},
            {"publish_year": "not a year"},
            {"purchase_date": "31/31/2023"},
            {"image_link": "not a url"},
            {"language_code": "english"},    # max_length=2
        ]:
            with self.subTest(bad=bad):
                self.refresh_cover.reset_mock()
                response = self._post(title="Should not be saved", **bad)

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "errorlist")
                self.assertEqual(self._snapshot(self._reload()), before)

    def test_inconsistent_sale_is_rejected_with_message(self):
        before = self._snapshot(self._reload())

        cases = {
            "set together": {"sale_date": "", "sale_price": 5},
            "purchased before": {"purchase_date": "", "purchase_price": ""},
            "before the purchase": {"sale_date": "2022-01-01"},
        }
        for message, overrides in cases.items():
            with self.subTest(message=message):
                response = self._post(title="Should not be saved", **overrides)

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, message)
                self.assertEqual(self._snapshot(self._reload()), before)

    # -- POST: image handling follows image_link ----------------------------

    def test_unchanged_image_link_does_not_refetch_images(self):
        self._post(title="Changed")

        self.refresh_cover.assert_not_called()
        self.assertEqual(self._reload().image_border_color, "aabbcc")

    def test_changed_image_link_refetches_images(self):
        self._post(image_link="https://example.com/new.jpg")

        self.refresh_cover.assert_called_once()
        self.assertEqual(self._reload().image_link, "https://example.com/new.jpg")

    def test_changed_embedded_field_requests_an_embedding(self):
        self._post(title="Changed")
        self.embed.assert_called_once()

    def test_unchanged_text_does_not_request_an_embedding(self):
        self._post(purchase_price=2000)
        self.embed.assert_not_called()

    # -- property check against the form itself -----------------------------

    def test_saved_book_matches_form_cleaned_data_for_random_payloads(self):
        """For arbitrary payloads: invalid ones change nothing, valid ones
        persist exactly what the form cleaned - for every field."""
        import random

        from library.forms import BookForm

        rng = random.Random(20261017)
        pick = rng.choice
        valid_seen = invalid_seen = 0

        faults = [
            {"title": "x" * 501}, {"author": "x" * 201}, {"publish_year": "abc"},
            {"number_of_pages": 0}, {"language_code": "eng"}, {"goodreads_id": "9" * 33},
            {"image_link": "nope"}, {"purchase_date": "2023-13-01"},
            {"purchase_price": -1}, {"sale_price": ""},      # price without date
            {"sale_date": "", "sale_price": 5},              # price without date
            {"purchase_date": "", "purchase_price": ""},     # sale without purchase
            {"sale_date": "2000-01-01"},                     # sale before purchase
        ]

        for _ in range(200):
            purchase = date(2020, 1, 1) + timedelta(days=rng.randrange(1000))
            sold = pick([True, False])
            overrides = dict(
                isbn=pick(["", "978-1-23-456789-0", "9780000000002", " 12 "]),
                title=pick(["", "T", "Ünïcode title", "x" * 500]),
                description=pick(["", "d", "multi\nline"]),
                author=pick(["", "A", "x" * 200]),
                publisher=pick(["", "P"]),
                publish_year=pick(["", 1999, 0]),
                first_publish_year=pick(["", 1500]),
                language_code=pick(["", "en", "ru"]),
                number_of_pages=pick(["", 1, 999]),
                goodreads_id=pick(["", "7"]),
                image_link=pick(["", "https://example.com/a.jpg"]),
                purchase_date=purchase,
                purchase_price=pick([0, 1, 1200]),
                sale_date=purchase + timedelta(days=rng.randrange(400)) if sold else "",
                sale_price=pick([0, 300]) if sold else "",
            )
            if rng.random() < 0.35:
                overrides.update(pick(faults))
            data = self._data(**overrides)
            form = BookForm(data)
            before = self._snapshot(self._reload())

            response = self.client.post(self.url, data)
            saved = self._snapshot(self._reload())

            if not form.is_valid():
                invalid_seen += 1
                self.assertEqual(response.status_code, 200, overrides)
                self.assertEqual(saved, before, overrides)
                continue

            valid_seen += 1
            self.assertEqual(response.status_code, 302, overrides)
            for name in self.FORM_FIELDS:
                self.assertEqual(saved[name], form.cleaned_data[name], (name, overrides))
            self.assertEqual(saved["image_border_color"], "aabbcc")

        # the generator must exercise both branches or the check proves little
        self.assertGreater(valid_seen, 80)
        self.assertGreater(invalid_seen, 40)


class TestBookUpdateFromKwargs(TestCase):
    def _book(self, **kwargs):
        from library.models import Book

        book = Book(title="Title", author="Author", description="", **kwargs)
        book.save()
        return book

    def test_sets_fields_without_saving(self):
        from library.models import Book

        book = self._book(publish_year=2000)

        book.update_from_kwargs(title="New", publish_year=None, sale_date=date(2024, 1, 1))

        self.assertEqual(
            (book.title, book.publish_year, book.sale_date), ("New", None, date(2024, 1, 1))
        )
        stored = Book.objects.get(pk=book.pk)
        self.assertEqual((stored.title, stored.publish_year, stored.sale_date), ("Title", 2000, None))

    def test_ignores_keys_that_are_not_fields(self):
        book = self._book()

        book.update_from_kwargs(title="New", not_a_field="x", notification_channel_id="y")

        self.assertEqual(book.title, "New")
        self.assertFalse(hasattr(book, "not_a_field"))
        self.assertFalse(hasattr(book, "notification_channel_id"))

    def test_never_changes_the_primary_key(self):
        from library.models import Book

        book = self._book()
        pk = book.pk
        other = self._book()

        book.update_from_kwargs(id=other.pk, pk=other.pk, title="New")
        book.save()

        self.assertEqual(book.pk, pk)
        self.assertEqual(Book.objects.get(pk=pk).title, "New")
        self.assertEqual(Book.objects.get(pk=other.pk).title, "Title")
        self.assertEqual(Book.objects.count(), 2)

    def test_empty_update_is_a_no_op(self):
        book = self._book()
        book.update_from_kwargs()
        self.assertEqual(book.title, "Title")

    def test_works_on_instances_with_deferred_fields(self):
        from library.models import Book

        book = self._book(publisher="Old")
        partial = Book.objects.defer("publisher", "description").get(pk=book.pk)

        partial.update_from_kwargs(publisher="New", description="Fresh")
        partial.save()

        stored = Book.objects.get(pk=book.pk)
        self.assertEqual((stored.publisher, stored.description), ("New", "Fresh"))
        self.assertEqual(stored.title, "Title")


class TestBookLifecycle(TestCase):
    _make_book = TestLibraryStats._make_book
    _add_review = TestLibraryStats._add_review

    def _lifecycle(self, **kwargs):
        from library.services.book_lifecycle import BookLifecycle

        defaults = dict(
            book_id=1, purchased=date(2023, 1, 1), purchase_price=100,
            sold=None, sale_price=None, pages=None, reads=(),
        )
        return BookLifecycle(**{**defaults, **kwargs})

    def test_unsold_unread_book_stays_in_backlog(self):
        lc = self._lifecycle()
        self.assertIsNone(lc.left_backlog_on)
        self.assertTrue(lc.is_owned and not lc.is_read)
        self.assertFalse(lc.unread_on(date(2022, 12, 31)))  # not bought yet
        self.assertTrue(lc.unread_on(date(2030, 1, 1)))

    def test_first_read_leaves_backlog_rereads_do_not(self):
        lc = self._lifecycle(reads=(date(2023, 2, 1), date(2023, 6, 1)))
        self.assertEqual(lc.left_backlog_on, date(2023, 2, 1))
        self.assertTrue(lc.unread_on(date(2023, 1, 31)))
        self.assertFalse(lc.unread_on(date(2023, 2, 1)))

    def test_sale_before_read_leaves_backlog_by_sale(self):
        lc = self._lifecycle(sold=date(2023, 2, 1), reads=(date(2023, 3, 1),))
        self.assertTrue(lc.left_by_sale)
        self.assertEqual(lc.left_backlog_on, date(2023, 2, 1))
        self.assertTrue(lc.is_read and not lc.is_owned)  # still counts as read

    def test_same_day_read_and_sale_counts_as_read(self):
        lc = self._lifecycle(sold=date(2023, 2, 1), reads=(date(2023, 2, 1),))
        self.assertFalse(lc.left_by_sale)
        self.assertEqual(lc.left_backlog_on, date(2023, 2, 1))

    def test_read_then_sold_leaves_by_read(self):
        lc = self._lifecycle(sold=date(2023, 3, 1), reads=(date(2023, 2, 1),))
        self.assertFalse(lc.left_by_sale)
        self.assertEqual(lc.left_backlog_on, date(2023, 2, 1))

    def test_load_lifecycles(self):
        from library.services.book_lifecycle import load_lifecycles

        a = self._make_book(
            "A", date(2023, 1, 1), 1000, 120,
            sale_date=date(2023, 6, 1), sale_price=300,
        )
        self._add_review(a, date(2023, 4, 1))
        self._add_review(a, date(2023, 2, 1))
        self._make_book("Not purchased")

        with self.assertNumQueries(2):
            lifecycles = load_lifecycles()

        self.assertEqual(len(lifecycles), 1)
        lc = lifecycles[0]
        self.assertEqual(
            (lc.book_id, lc.purchased, lc.purchase_price, lc.sold, lc.sale_price, lc.pages),
            (a.pk, date(2023, 1, 1), 1000, date(2023, 6, 1), 300, 120),
        )
        self.assertEqual(lc.reads, (date(2023, 2, 1), date(2023, 4, 1)))  # oldest first

    def test_stats_accept_preloaded_lifecycles_without_queries(self):
        from library.services.book_lifecycle import load_lifecycles
        from library.services.library_stats import (
            get_library_timeline,
            get_median_shelf_days,
            get_monthly_backlog_flow,
            get_yearly_purchase_stats,
        )

        a = self._make_book("A", date(2023, 1, 1), 100)
        self._add_review(a, date(2023, 2, 1))
        lifecycles = load_lifecycles()

        with self.assertNumQueries(0):
            get_library_timeline(lifecycles)
            get_median_shelf_days(lifecycles)
            get_monthly_backlog_flow(2023, lifecycles)
            get_yearly_purchase_stats(lifecycles)



class BookEventReviewTextTests(TestCase):
    def _render(self, review_text):
        from django.template.loader import render_to_string
        from library.services.book_events import BookReadEvent

        event = BookReadEvent(
            book_id=1, review_id=2, read_date=date(2011, 1, 1),
            rating=4, review_text=review_text,
        )
        return render_to_string(
            "library/partials/book_event.html",
            {"book": Mock(id=1), "book_event": event},
        )

    def test_review_text_shown_in_event_box(self):
        html = self._render("Loved it\nTwice")
        self.assertIn("Loved it<br>Twice", html)

    def test_no_review_text_no_paragraph(self):
        self.assertNotIn("event-review-text", self._render(""))


class BoldLabelsTests(TestCase):
    def test_lead_ins_are_emphasised(self):
        from library.templatetags.library_extras import bold_labels, render_markdown

        html = bold_labels(render_markdown("Plot.\n\nVibe: calm\n\nGood to know: slow\n\nSimilar to: X"))
        for label in ("Vibe:", "Good to know:", "Similar to:"):
            self.assertIn(f'<strong class="desc-label">{label}</strong>', html)
        self.assertIn("<p>Plot.</p>", html)


class RenderMarkdownSafetyTests(TestCase):
    def render(self, text):
        from library.templatetags.library_extras import render_markdown

        return render_markdown(text)

    def test_raw_html_is_escaped(self):
        out = self.render("Hello <script>alert(1)</script> <img src=x onerror=alert(2)>")
        self.assertNotIn("<script", out)
        self.assertNotIn("<img", out)
        self.assertIn("&lt;script&gt;", out)

    def test_raw_html_block_is_escaped(self):
        out = self.render('<div onclick="x()">hi</div>\n\n<iframe src="//evil"></iframe>')
        self.assertNotIn("<div", out)
        self.assertNotIn("<iframe", out)

    def test_unsafe_url_schemes_are_dropped(self):
        for url in ("javascript:alert(3)", "JaVaScRiPt:alert(3)", "java&#x73;cript:alert(3)", "data:text/html,x", "vbscript:x"):
            out = self.render(f"[x]({url})")
            self.assertNotIn("href", out, url)
        self.assertNotIn("src=", self.render("![x](javascript:alert(1))"))

    def test_safe_links_are_kept(self):
        for url in ("http://a.com/x", "https://a.com", "mailto:a@b.com", "/library/books/1/"):
            self.assertIn(f'href="{url}"', self.render(f"[x]({url})"))

    def test_normal_markdown_still_renders(self):
        out = self.render("Para *em* **strong**\n\n- a\n- b\n\n# Title\n\n#hashtag")
        self.assertIn("<em>em</em>", out)
        self.assertIn("<strong>strong</strong>", out)
        self.assertIn("<li>a</li>", out)
        self.assertIn("<h1>Title</h1>", out)
        self.assertIn("<p>#hashtag</p>", out)

    def test_repeated_calls_do_not_leak_state(self):
        self.assertEqual(self.render("[a][r]\n\n[r]: http://x.com"), self.render("[a][r]\n\n[r]: http://x.com"))
        self.assertNotIn("href", self.render("[a][r]"))

    def test_no_global_patching(self):
        from markdown.blockprocessors import HashHeaderProcessor

        self.render("x")
        self.assertNotIn("(?P<level>#{1,6}) ", HashHeaderProcessor.RE.pattern.replace("\n", ""))


class BookStatusTests(TestCase):
    def _status(self, **fields):
        from library.models import Book, Review
        from library.services.book_status import get_book_status

        ratings = fields.pop("ratings", [])
        book = Book(title="B", author="A", **fields)
        book.save()
        for rating in ratings:
            Review.objects.create(book=book, rating=rating, date_read=date(2024, 1, 1))
        return get_book_status(Book.objects.prefetch_related("reviews").get(pk=book.pk))

    def test_not_owned_unread(self):
        status = self._status()
        self.assertEqual((status.ownership, status.is_read, status.rating), ("not owned", False, None))

    def test_owned_read_rating_is_rounded_average(self):
        status = self._status(purchase_date=date(2023, 1, 1), ratings=[4, 5])
        self.assertEqual((status.ownership, status.is_read, status.rating), ("owned", True, 4))

    def test_sold(self):
        status = self._status(purchase_date=date(2023, 1, 1), sale_date=date(2024, 1, 1), sale_price=100)
        self.assertEqual(status.ownership, "sold")


class BookListPageTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from library.models import Book

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.owned = Book(title="Kept", author="A", purchase_date=date(2020, 1, 1))
        self.sold = Book(title="Gone", author="A", purchase_date=date(2020, 1, 1), sale_date=date(2021, 1, 1), sale_price=100)
        self.wish = Book(title="Wish", author="A")
        for book in (self.owned, self.sold, self.wish):
            book.save()

    def _get(self, **params):
        return self.client.get(reverse("library:book_list"), params, HTTP_HOST="127.0.0.1")

    def test_quick_filters_render_and_mark_the_active_one(self):
        resp = self._get(search="#own & ~#read")
        self.assertContains(resp, "filter-chip active")
        self.assertContains(resp, 'aria-current="page">unread</a>')
        self.assertNotContains(resp, 'aria-current="page">all</a>')

    def test_quick_filters_hide_list_chips_until_the_list_exists(self):
        from library.models import List
        from library.services.book_search import quick_filters

        self.assertEqual([label for label, _ in quick_filters()], ["all", "unread", "read"])
        List.objects.create(name="Next Reads")
        List.objects.create(name="Sell")
        self.assertEqual(
            [label for label, _ in quick_filters()], ["all", "next reads", "unread", "read", "to sell"]
        )

    def test_quick_filter_queries_select_the_expected_books(self):
        from library.models import List
        from library.services import lists
        from library.services.book_search import quick_filters

        lists.add_books(List.objects.create(name="Next Reads"), [self.owned.pk, self.wish.pk])
        lists.add_books(List.objects.create(name="Sell"), [self.owned.pk, self.sold.pk])
        titles = {
            label: sorted(b.title for b in self._get(search=query).context["page"].object_list)
            for label, query in quick_filters()
        }
        self.assertEqual(titles["all"], ["Gone", "Kept", "Wish"])
        self.assertEqual(titles["next reads"], ["Kept"])
        self.assertEqual(titles["unread"], ["Kept"])
        self.assertEqual(titles["read"], [])
        self.assertEqual(titles["to sell"], ["Kept"])

    def test_more_filters_are_grouped_and_use_the_current_year(self):
        from library.models import List
        from library.services.book_search import more_filters

        year = date.today().year
        groups = dict(more_filters())
        self.assertEqual(list(groups), ["Reading", "Library", "Clean-up"])
        self.assertIn((f"bought {year}", f"#bought:{year}"), groups["Library"])
        self.assertNotIn("gifts", [label for label, _ in groups["Library"]])
        List.objects.create(name="Gifts")
        self.assertIn("gifts", [label for label, _ in dict(more_filters())["Library"]])

    def test_read_year_chips_cover_years_with_reviews_most_recent_first(self):
        from library.models import Review
        from library.services.book_search import READ_YEAR_CHIPS, more_filters

        for y in (2019, 2021, 2021, 2023, 2024, 2025):
            Review.objects.create(book=self.owned, date_read=date(y, 5, 1))
        labels = [label for label, _ in dict(more_filters())["Library"] if label.startswith("read ")]
        self.assertEqual(labels, ["read 2025", "read 2024", "read 2023", "read 2021"])
        self.assertEqual(len(labels), READ_YEAR_CHIPS)
        self.assertIn(("read 2025", "#read:2025"), dict(more_filters())["Library"])

    def test_every_more_filter_parses_and_runs(self):
        from library.models import Book
        from library.services.book_search import more_filters

        for _, chips in more_filters():
            for label, query in chips:
                with self.subTest(label=label):
                    list(Book.objects.search(query))

    def test_more_chip_matching_the_search_is_marked_active(self):
        resp = self._get(search="#own & ~#read & #pages<250")
        self.assertEqual(resp.context["more_active"], "short unread")
        self.assertContains(resp, "short unread &#9662;")
        self.assertIsNone(self._get(search="#own & ~#read").context["more_active"])

    def test_sold_card_has_sold_class_and_wishlist_does_not(self):
        content = self._get().content.decode()
        self.assertEqual(content.count("book-sold"), 1)
        self.assertEqual(content.count("book-not-owned"), 2)

    def test_no_results_shows_empty_state_with_clear_link(self):
        resp = self._get(search="nothing-matches-this")
        self.assertContains(resp, 'id="no-results"')
        self.assertContains(resp, "Clear search")

    def test_results_have_no_empty_state(self):
        self.assertNotContains(self._get(), "no-results")


class SearchGrammarTests(TestCase):
    def setUp(self):
        from library.models import Book, Review

        def book(title, **fields):
            b = Book(title=title, author=fields.pop("author", "Someone"), description="", **fields)
            b.save()
            return b

        self.short = book("Short", number_of_pages=120, first_publish_year=1920, language_code="en",
                          purchase_date=date(2026, 3, 5), isbn="1")
        self.long = book("Long", number_of_pages=800, first_publish_year=1990, language_code="ru",
                         purchase_date=date(2025, 12, 31), sale_date=date(2026, 1, 15), sale_price=1)
        self.bare = book("Bare")
        Review.objects.create(book=self.short, date_read=date(2025, 6, 1), rating=4, review="Lovely")
        Review.objects.create(book=self.long, date_read=date(2024, 2, 29), rating=3, review="")

    def titles(self, query):
        from library.models import Book

        return sorted(b.title for b in Book.objects.search(query))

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


class LanguageCodeMigrationTests(TestCase):
    def test_stray_values_are_normalised(self):
        from importlib import import_module

        # The CheckConstraint rejects such rows now, so feed the migration a stub.
        rows = [Mock(pk=i, language_code=code) for i, code in enumerate(["RU", "ру", "Dutch; Flemish", "Portuguese", "en"])]
        updated = {}
        book_model = Mock()
        book_model.objects.exclude.return_value.exclude.return_value = rows
        book_model.objects.filter.side_effect = lambda pk: Mock(
            update=lambda language_code: updated.__setitem__(pk, language_code)
        )
        apps = Mock(get_model=Mock(return_value=book_model))
        import_module("library.migrations.0027_normalize_language_codes").normalize_language_codes(apps, None)
        self.assertEqual(updated, {0: "ru", 1: "ru", 2: "nl", 3: "pt"})


class LanguageConstraintTests(TestCase):
    def test_db_rejects_raw_language_values(self):
        from django.db import IntegrityError, transaction
        from library.models import Book

        for bad in ["EN", "eng", "e"]:
            with self.subTest(bad=bad), self.assertRaises(IntegrityError), transaction.atomic():
                Book(title="B", author="A", language_code=bad).save()
        for ok in [None, "", "en"]:
            Book(title="B", author="A", language_code=ok).save()

    def test_model_validation_rejects_non_iso_codes(self):
        from django.core.exceptions import ValidationError
        from library.models import Book

        for bad in ["EN", "/l", "eng"]:
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                Book._meta.get_field("language_code").clean(bad, None)


class ToLanguageCodeTests(TestCase):
    def test_names_and_codes(self):
        from library.populate.models import to_language_code

        cases = {
            "Armenian": "hy", "Bengali": "bn", "Slovenian": "sl", "Belarusian": "be",
            "/languages/fre": "fr", "German": "de", "Dutch": "nl", "English": "en", "Russian": "ru",
            "/languages/eng": "en", "/languages/rus": "ru", "rus": "ru", "EN": "en", " fr ": "fr",
            "Klingon": None, "": None, None: None, "Renglish": None, "/languages/xxx": None,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(to_language_code(raw), expected)

    def test_unknown_is_logged(self):
        from library.populate.models import to_language_code

        with self.assertLogs("library.populate.models", "WARNING"):
            to_language_code("Klingon")


class BookListCountTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from library.models import Book

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        for title in ("Alpha", "Beta", "Alphabet"):
            Book(title=title, author="A", description="").save()

    def test_count_shown_on_full_page(self):
        resp = self.client.get(reverse("library:book_list"), HTTP_HOST="127.0.0.1")
        self.assertContains(resp, "3 books")
        self.assertNotContains(resp, "hx-swap-oob")

    def test_count_follows_search_via_oob(self):
        resp = self.client.get(
            reverse("library:book_list"), {"search": "Alpha"},
            HTTP_HOST="127.0.0.1", HTTP_HX_REQUEST="true",
        )
        self.assertContains(resp, "hx-swap-oob")
        self.assertContains(resp, "2 books found")

class TestGraphQL(TestCase):
    QUERY = "{ books(search: \"%s\") { title isOwned isSold averageRating reviews { rating } works { title } lists { slug } } }"

    def setUp(self):
        from library.models import Book, List, Review, Work

        self.owned = Book(title="Owned", author="A", purchase_date=date(2020, 1, 1))
        self.sold = Book(
            title="Sold", author="B", purchase_date=date(2020, 1, 1),
            sale_date=date(2021, 1, 1), sale_price=100,
        )
        for b in (self.owned, self.sold):
            b.save()
        Review.objects.create(book=self.owned, rating=4, date_read=date(2022, 1, 1))
        Review.objects.create(book=self.owned, rating=2, date_read=date(2023, 1, 1))
        Work.objects.create(book=self.owned, title="W")
        lst = List.objects.create(name="Fav")
        lst.assignments.create(book=self.owned)
        self.user = get_user_model().objects.create_user("u", password="p")

    def post(self, query, **extra):
        import json

        return self.client.post(
            reverse("library:graphql"),
            json.dumps({"query": query}),
            content_type="application/json",
            **extra,
        )

    def test_requires_authentication(self):
        self.assertEqual(self.post(self.QUERY % "").status_code, 401)

    def test_invalid_token_rejected(self):
        resp = self.post(self.QUERY % "", HTTP_AUTHORIZATION="Token nope")
        self.assertEqual(resp.status_code, 401)

    def test_token_auth(self):
        _, key = ApiToken.issue(self.user)
        resp = self.post(self.QUERY % "", HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()["data"]["books"]), 2)

    def test_token_is_stored_hashed(self):
        token, key = ApiToken.issue(self.user)
        self.assertNotIn(key, token.key_hash)
        self.assertEqual(token.key_hash, ApiToken.hash_key(key))

    def test_expired_token_rejected(self):
        token, key = ApiToken.issue(self.user, expires_in_days=1)
        self.assertEqual(self.post(self.QUERY % "", HTTP_AUTHORIZATION=f"Token {key}").status_code, 200)
        token.expires_at = timezone.now() - timedelta(seconds=1)
        token.save()
        self.assertEqual(self.post(self.QUERY % "", HTTP_AUTHORIZATION=f"Token {key}").status_code, 401)

    def test_generate_api_token_command(self):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        call_command("generate_api_token", "u", "--expires-in-days", "30", stdout=out)
        key = next(l for l in out.getvalue().splitlines() if l.startswith("Token: "))[7:]
        self.assertIsNotNone(ApiToken.authenticate(key))
        call_command("generate_api_token", "u", "--revoke-existing", stdout=StringIO())
        self.assertIsNone(ApiToken.authenticate(key))

    def test_session_auth_nested_data(self):
        self.client.force_login(self.user)
        data = self.post(self.QUERY % "#own").json()["data"]["books"]
        self.assertEqual([b["title"] for b in data], ["Owned"])
        book = data[0]
        self.assertTrue(book["isOwned"])
        self.assertEqual(book["averageRating"], 3.0)
        self.assertEqual(len(book["reviews"]), 2)
        self.assertEqual(book["works"], [{"title": "W"}])
        self.assertEqual(book["lists"], [{"slug": "fav"}])

    def test_structured_filters(self):
        self.client.force_login(self.user)
        sold = self.post("{ books(sold: true) { title isSold } }").json()["data"]["books"]
        self.assertEqual(sold, [{"title": "Sold", "isSold": True}])
        unowned = self.post("{ books(owned: false) { title } }").json()["data"]["books"]
        self.assertEqual(unowned, [{"title": "Sold"}])
        read = self.post("{ books(read: true) { title } }").json()["data"]["books"]
        self.assertEqual(read, [{"title": "Owned"}])
        in_list = self.post('{ books(list: "fav") { title } }').json()["data"]["books"]
        self.assertEqual(in_list, [{"title": "Owned"}])

    def test_no_n_plus_one(self):
        from library.models import Book, Review

        self.client.force_login(self.user)
        for i in range(5):
            b = Book(title=f"B{i}", author="X")
            b.save()
            Review.objects.create(book=b, rating=3, date_read=date(2022, 1, 1))
        with self.assertNumQueries(6):
            resp = self.post(self.QUERY % "")
        self.assertNotIn("errors", resp.json())


class PublicPagesTests(TestCase):
    def test_login_page_renders_form(self):
        resp = self.client.get(reverse("login"))
        self.assertContains(resp, "public-panel")
        self.assertContains(resp, 'name="username"')

    def test_login_failure_shows_error(self):
        resp = self.client.post(reverse("login"), {"username": "x", "password": "y"})
        self.assertContains(resp, "alert-danger")

    def test_home_anonymous_redirects_to_login(self):
        resp = self.client.get(reverse("home"))
        self.assertRedirects(resp, f"{reverse('login')}?next=/")

    def test_home_authenticated_links_to_library(self):
        user = get_user_model().objects.create_user("reader", password="pw")
        self.client.force_login(user)
        resp = self.client.get(reverse("home"))
        self.assertContains(resp, "Hi reader")
        self.assertContains(resp, reverse("library:book_list"))


class ImageEndpointTests(TestCase):
    def setUp(self):
        import io
        from PIL import Image
        from library.models import Book, ImageData

        self.user = get_user_model().objects.create_user("reader", password="pw")
        self.book = Book(title="T", author="A", isbn="1")
        self.book.save()
        buf = io.BytesIO()
        Image.new("RGB", (20, 20), "red").save(buf, format="PNG")
        self.image = ImageData(book=self.book, original_image_blob=buf.getvalue())
        self.image.save()
        self.cover = reverse("library:book_cover", args=(self.book.pk,))
        self.thumb = reverse("library:book_thumbnail", args=(self.book.pk,))

    def test_anonymous_is_redirected_to_login(self):
        for url in (self.cover, self.thumb):
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_unknown_book_is_404(self):
        self.client.force_login(self.user)
        for name in ("library:book_cover", "library:book_thumbnail"):
            self.assertEqual(self.client.get(reverse(name, args=(9999,))).status_code, 404)

    def test_content_types_match_the_data(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.cover)["Content-Type"], "image/png")
        self.assertEqual(self.client.get(self.thumb)["Content-Type"], "image/jpeg")

    def test_conditional_get_returns_304(self):
        self.client.force_login(self.user)
        etag = self.client.get(self.cover)["ETag"]
        resp = self.client.get(self.cover, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(resp.status_code, 304)

    def test_changing_image_changes_etag_and_url_version(self):
        from datetime import datetime, timezone
        from library.models import Book, ImageData

        self.client.force_login(self.user)
        old_etag = self.client.get(self.cover)["ETag"]
        old_url = Book.objects.select_related("book_image").get(pk=self.book.pk).cover_url
        ImageData.objects.filter(pk=self.book.pk).update(
            updated_at=datetime(2030, 1, 1, tzinfo=timezone.utc)
        )
        self.assertNotEqual(self.client.get(self.cover)["ETag"], old_etag)
        new_url = Book.objects.select_related("book_image").get(pk=self.book.pk).cover_url
        self.assertNotEqual(old_url, new_url)

    def test_with_cover_builds_urls_without_loading_blobs(self):
        from library.models import Book

        book = Book.objects.with_cover().get(pk=self.book.pk)
        with self.assertNumQueries(0):
            self.assertIn("?v=", book.thumbnail_url)
            self.assertIn("?v=", book.cover_url)
        loaded = book.book_image.get_deferred_fields()
        self.assertEqual(loaded, {"original_image_blob", "thumbnail_image_blob"})

    def test_book_list_and_detail_never_load_image_blobs(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.force_login(self.user)
        for url in (reverse("library:book_list"), reverse("library:book_detail", args=(self.book.pk,))):
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200)
            selects = [q["sql"] for q in ctx.captured_queries if "library_imagedata" in q["sql"]]
            self.assertFalse(any("original_image_blob" in s or "thumbnail_image_blob" in s for s in selects), url)

    def test_versioned_url_is_cached_long_unversioned_revalidates(self):
        self.client.force_login(self.user)
        self.assertIn("immutable", self.client.get(self.cover + "?v=1")["Cache-Control"])
        self.assertIn("no-cache", self.client.get(self.cover)["Cache-Control"])


class TestGraphQLQueries(TestCase):
    def setUp(self):
        from library.models import Book, List, Review, Work

        self.books = []
        for i, title in enumerate(["Alpha", "Beta", "Gamma"]):
            b = Book(title=title, author="Au", purchase_date=date(2020, 1, 1))
            b.save()
            self.books.append(b)
        self.alpha = self.books[0]
        self.review = Review.objects.create(book=self.alpha, rating=5, date_read=date(2022, 1, 1))
        self.work = Work.objects.create(book=self.alpha, title="W1")
        Work.objects.create(book=self.books[1], title="W2")
        self.list = List.objects.create(name="Fav")
        self.list.assignments.create(book=self.alpha)
        self.client.force_login(get_user_model().objects.create_user("u", password="p"))

    def run_query(self, query):
        import json

        resp = self.client.post(
            reverse("library:graphql"),
            json.dumps({"query": query}),
            content_type="application/json",
        )
        body = resp.json()
        self.assertNotIn("errors", body)
        return body["data"]

    def test_book_by_id(self):
        data = self.run_query('{ book(id: %d) { title author isRead } }' % self.alpha.pk)
        self.assertEqual(data["book"], {"title": "Alpha", "author": "Au", "isRead": True})

    def test_book_missing_returns_null(self):
        self.assertIsNone(self.run_query("{ book(id: 99999) { title } }")["book"])

    def test_reviews_filtered_by_book(self):
        data = self.run_query('{ reviews(bookId: %d) { rating book { title } } }' % self.alpha.pk)
        self.assertEqual(data["reviews"], [{"rating": 5, "book": {"title": "Alpha"}}])
        self.assertEqual(self.run_query("{ reviews(bookId: %d) { id } }" % self.books[1].pk)["reviews"], [])

    def test_works_filtered_by_book(self):
        self.assertEqual(len(self.run_query("{ works { id } }")["works"]), 2)
        data = self.run_query("{ works(bookId: %d) { title } }" % self.alpha.pk)
        self.assertEqual(data["works"], [{"title": "W1"}])

    def test_lists_and_list_by_slug(self):
        self.assertEqual(self.run_query("{ lists { slug } }")["lists"], [{"slug": "fav"}])
        data = self.run_query('{ list(slug: "fav") { name books { title } } }')
        self.assertEqual(data["list"], {"name": "Fav", "books": [{"title": "Alpha"}]})
        self.assertIsNone(self.run_query('{ list(slug: "nope") { name } }')["list"])

    def test_search_and_pagination(self):
        data = self.run_query('{ books(search: "Beta") { title } }')
        self.assertEqual(data["books"], [{"title": "Beta"}])
        page = self.run_query("{ books(limit: 2, offset: 1) { id } }")["books"]
        self.assertEqual(len(page), 2)
        self.assertEqual(self.run_query("{ books(limit: 0) { id } }")["books"], [])

    def test_read_filter_unread(self):
        data = self.run_query("{ books(read: false) { title } }")
        self.assertEqual({b["title"] for b in data["books"]}, {"Beta", "Gamma"})

    def test_schema_is_read_only(self):
        import json

        resp = self.client.post(
            reverse("library:graphql"),
            json.dumps({"query": 'mutation { deleteBook(id: 1) { id } }'}),
            content_type="application/json",
        )
        self.assertIn("errors", resp.json())
        self.assertEqual(self.alpha.__class__.objects.count(), 3)

    def test_invalid_query_reports_errors(self):
        import json

        resp = self.client.post(
            reverse("library:graphql"),
            json.dumps({"query": "{ books { nonexistent } }"}),
            content_type="application/json",
        )
        self.assertIn("errors", resp.json())

    def raw_query(self, query):
        import json

        return self.client.post(
            reverse("library:graphql"),
            json.dumps({"query": query}),
            content_type="application/json",
        ).json()

    def test_deeply_nested_query_rejected(self):
        query = "{ books " + "{ reviews { book " * 5 + "{ id }" + " } }" * 5 + " }"
        errors = self.raw_query(query).get("errors")
        self.assertTrue(errors)
        self.assertIn("depth", errors[0]["message"].lower())

    def test_too_many_aliases_rejected(self):
        query = "{ " + " ".join(f"a{i}: lists {{ slug }}" for i in range(30)) + " }"
        self.assertTrue(self.raw_query(query).get("errors"))

    def test_list_fields_are_paginated(self):
        for field in ("reviews", "works", "lists"):
            self.assertEqual(self.run_query("{ %s(limit: 0) { id } }" % field)[field], [])
        self.assertEqual(len(self.run_query("{ works(limit: 1) { id } }")["works"]), 1)
        self.assertEqual(len(self.run_query("{ works(limit: 5, offset: 1) { id } }")["works"]), 1)

    def test_introspection_disabled_outside_development(self):
        from library.graphql import schema as schema_module

        with override_settings(DEVELOPMENT=False):
            import importlib

            try:
                importlib.reload(schema_module)
                result = schema_module.schema.execute_sync("{ __schema { types { name } } }")
            finally:
                importlib.reload(schema_module)
        self.assertTrue(result.errors)

    def test_session_post_requires_csrf_when_not_debug(self):
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        client.force_login(get_user_model().objects.get(username="u"))
        with override_settings(DEBUG=False):
            resp = client.post(
                reverse("library:graphql"), '{"query": "{ lists { slug } }"}',
                content_type="application/json",
            )
        self.assertEqual(resp.status_code, 403)

    def test_token_post_skips_csrf(self):
        from django.test import Client
        _, key = ApiToken.issue(get_user_model().objects.get(username="u"))
        with override_settings(DEBUG=False):
            resp = Client(enforce_csrf_checks=True).post(
                reverse("library:graphql"), '{"query": "{ lists { slug } }"}',
                content_type="application/json", HTTP_AUTHORIZATION=f"Token {key}",
            )
        self.assertEqual(resp.status_code, 200)


class FullTextSearchTests(TestCase):
    def setUp(self):
        from library.models import Book

        self.Book = Book

    def book(self, title, author="Someone", description="", **fields):
        b = self.Book(title=title, author=author, description=description, **fields)
        b.save()
        return b

    def titles(self, query):
        return [b.title for b in self.Book.objects.search(query)]

    def test_quoted_phrase_matches_the_words_together(self):
        self.book("The Road")
        self.book("Road to the Sea")
        self.assertEqual(self.titles('"the road"'), ["The Road"])

    def test_ignores_case_in_cyrillic(self):
        self.book("Мастер и Маргарита")
        self.assertEqual(self.titles("МАСТЕР"), ["Мастер и Маргарита"])

    def test_ignores_accents(self):
        self.book("Gödel, Escher, Bach")
        self.book("Pedro Páramo")
        self.assertEqual(self.titles("godel"), ["Gödel, Escher, Bach"])
        self.assertEqual(self.titles("paramo"), ["Pedro Páramo"])

    def test_yo_matches_ye(self):
        self.book("Ёлка")
        self.book("Берёза")
        self.assertEqual(self.titles("елка"), ["Ёлка"])
        self.assertEqual(self.titles("береза"), ["Берёза"])

    def test_plain_words_match_by_prefix_not_inside_words(self):
        self.book("Pratchett Omnibus")
        self.book("Start Here")
        self.assertEqual(self.titles("pratch"), ["Pratchett Omnibus"])
        self.assertEqual(self.titles("art"), [])

    def test_searches_works_lists_publisher_and_isbn(self):
        from library.services import lists

        anthology = self.book("Collected", publisher="Penguin", isbn="9780140449136")
        anthology.works.create(title="Bartleby the Scrivener")
        lists.add_books(lists.create_list("Weird Horror"), [anthology.pk])
        self.book("Other")
        for query in ("scrivener", "horror", "penguin", "978-0-14044-9136", "9780140449136"):
            with self.subTest(query=query):
                self.assertEqual(self.titles(query), ["Collected"])

    def test_index_follows_edits(self):
        from library.models import List
        from library.services import lists

        b = self.book("Old Title", description="about whales")
        work = b.works.create(title="Moby")
        reading = lists.create_list("Sea")
        lists.add_books(reading, [b.pk])

        self.assertEqual(self.titles("moby sea whales old"), ["Old Title"])

        self.Book.objects.filter(pk=b.pk).update(title="New Title")  # bypasses save()
        self.assertEqual(self.titles("old"), [])
        self.assertEqual(self.titles("new"), ["New Title"])

        work.title = "Dick"
        work.save()
        self.assertEqual(self.titles("moby"), [])
        self.assertEqual(self.titles("dick"), ["New Title"])

        List.objects.filter(pk=reading.pk).update(name="Ocean")
        self.assertEqual(self.titles("sea"), [])
        self.assertEqual(self.titles("ocean"), ["New Title"])

        lists.remove_book(reading, b.pk)
        self.assertEqual(self.titles("ocean"), [])

        work.delete()
        self.assertEqual(self.titles("dick"), [])

        b.delete()
        self.assertEqual(self.titles("new"), [])

    def test_best_match_comes_first(self):
        self.book("Whale songs", description="sailors")
        self.book("Sailors", description="a long tale about a whale")
        self.book("Dolphins", author="Whale Watcher")
        self.assertEqual(self.titles("whale"), ["Whale songs", "Dolphins", "Sailors"])

    def test_explicit_sort_overrides_relevance(self):
        self.book("B whale")
        self.book("A", description="whale")
        self.assertEqual(self.titles("whale #by:title"), ["A", "B whale"])

    def test_relevance_sort_without_text_terms_does_not_fail(self):
        self.book("Only")
        self.assertEqual(self.titles("#by:relevance"), ["Only"])

    def test_negated_term_is_not_ranked_or_matched(self):
        self.book("Whales")
        self.book("Whales and sharks")
        self.assertEqual(self.titles("whale ~shark"), ["Whales"])

    def test_odd_input_does_not_raise(self):
        self.book("Plain")
        for query in ('a"b', "-", "*", "'", "NEAR(a b)", "title:x", "a AND", "^x", "x:"):
            with self.subTest(query=query):
                list(self.Book.objects.search(query))

    def test_author_and_title_terms(self):
        self.book("Guards! Guards!", author="Terry Pratchett")
        self.book("Pratchett Studies", author="Someone Else")
        self.assertEqual(self.titles('#author:"Terry Pratchett"'), ["Guards! Guards!"])
        self.assertEqual(self.titles("#title:pratchett"), ["Pratchett Studies"])

    def test_snippet_marks_the_hit_in_the_description(self):
        self.book("Whale", description="Ishmael goes to sea. " * 10 + "A great whale appears.")
        found = self.Book.objects.search("whale").get()
        self.assertIn("\x02whale\x03", found.search_snippet)

    def test_snippet_template_filter_escapes_html_and_strips_markdown(self):
        from library.templatetags.library_extras import search_snippet

        rendered = search_snippet("**Bold** <script>x</script> [a \x02link\x03](http://e.com)")
        self.assertEqual(rendered, "Bold &lt;script&gt;x&lt;/script&gt; a <mark>link</mark>")

    def test_listing_shows_the_matching_part_of_the_description(self):
        from django.contrib.auth import get_user_model

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.book("Whale", description="Intro. " * 40 + "Then a great narwhal appears.")
        page = self.client.get(reverse("library:book_list"), {"search": "narwhal"})
        self.assertContains(page, '<mark>narwhal</mark>')
        self.assertContains(page, 'class="search-snippet"')
        plain = self.client.get(reverse("library:book_list"), {"search": "whale"})
        self.assertNotContains(plain, "search-snippet")


class TestReviewViews(TestCase):
    def setUp(self):
        from library.models import Book

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.book = Book(title="Dune", author="Herbert", description="")
        self.book.save()
        self.other = Book(title="Emma", author="Austen", description="")
        self.other.save()
        self.add_url = reverse("library:review_add", args=[self.book.id])
        self.detail_url = reverse("library:book_detail", args=[self.book.id])

    def _review(self, book=None, **kwargs):
        from library.models import Review

        return Review.objects.create(
            book=book or self.book, date_read=date(2024, 1, 2), **kwargs
        )

    def test_add_valid_redirects_and_creates(self):
        response = self.client.post(
            self.add_url, {"date_read": "2024-03-04", "rating": "4", "review": "Good"}
        )
        self.assertRedirects(response, self.detail_url, fetch_redirect_response=False)
        review = self.book.reviews.get()
        self.assertEqual((review.rating, review.review), (4, "Good"))

    def test_add_invalid_rerenders_with_errors_and_input(self):
        response = self.client.post(
            self.add_url, {"date_read": "not-a-date", "rating": "9", "review": "Typed"}
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.book.reviews.count(), 0)
        form = response.context["form"]
        self.assertIn("date_read", form.errors)
        self.assertIn("rating", form.errors)
        self.assertContains(response, "Typed", status_code=422)
        self.assertContains(response, "not-a-date", status_code=422)

    def test_get_forms(self):
        self.assertEqual(self.client.get(self.add_url).status_code, 200)
        review = self._review(rating=3, review="Okay")
        url = reverse("library:review_edit", args=[self.book.id, review.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Okay")

    def test_edit_valid_updates(self):
        review = self._review(rating=3)
        url = reverse("library:review_edit", args=[self.book.id, review.id])
        response = self.client.post(url, {"date_read": "2024-05-06", "rating": "5"})
        self.assertRedirects(response, self.detail_url, fetch_redirect_response=False)
        review.refresh_from_db()
        self.assertEqual((review.date_read, review.rating), (date(2024, 5, 6), 5))

    def test_edit_invalid_keeps_review_unchanged(self):
        review = self._review(rating=3)
        url = reverse("library:review_edit", args=[self.book.id, review.id])
        response = self.client.post(url, {"date_read": "2024-05-06", "rating": "0"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("rating", response.context["form"].errors)
        review.refresh_from_db()
        self.assertEqual((review.date_read, review.rating), (date(2024, 1, 2), 3))

    def test_edit_review_of_other_book_404(self):
        review = self._review(book=self.other)
        url = reverse("library:review_edit", args=[self.book.id, review.id])
        self.assertEqual(self.client.get(url).status_code, 404)
        response = self.client.post(url, {"date_read": "2024-05-06"})
        self.assertEqual(response.status_code, 404)
        review.refresh_from_db()
        self.assertEqual(review.date_read, date(2024, 1, 2))


# --- External HTTP clients ---------------------------------------------------

import json as _json
import re as _re
from pathlib import Path as _Path

import requests as _requests

from library import http_client as _http_client
from library.populate.goodreads import GoodreadsClient
from library.populate.open_library_client import OpenLibraryClient, get_year

_TESTDATA = _Path(__file__).parent / "testdata"


def _fixture(name):
    return (_TESTDATA / name).read_text()


def _response(status=200, text="", url="https://example.com"):
    resp = _requests.Response()
    resp.status_code = status
    resp._content = text.encode()
    resp.url = url
    return resp


def _goodreads_html(next_data):
    return (
        '<html><body><script id="__NEXT_DATA__" type="application/json">'
        f"{next_data}</script></body></html>"
    )


class FakeSession:
    """Stands in for http_client.session; maps URL substring -> Response or exception."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        for needle, result in self.routes.items():
            if needle in url:
                if isinstance(result, Exception):
                    raise result
                return result
        return _response(404, "{}")


class HttpHelperTests(TestCase):
    def test_get_passes_default_timeout_and_raises_for_status(self):
        session = FakeSession({"ok": _response(200, "x"), "bad": _response(503)})
        with patch.object(_http_client, "session", session):
            self.assertEqual(_http_client.get("https://h/ok").text, "x")
            with self.assertRaises(_requests.HTTPError):
                _http_client.get("https://h/bad")
        self.assertEqual(session.calls[0][1]["timeout"], _http_client.DEFAULT_TIMEOUT)

    def test_no_outbound_call_bypasses_helper(self):
        root = _Path(__file__).parent
        pattern = _re.compile(r"\brequests\.(get|post|put|delete|head|request)\(|session\.get\(")
        offenders = [
            str(p.relative_to(root))
            for p in root.rglob("*.py")
            if p.name not in ("http_client.py", "tests.py", "test_browser.py")
            and "migrations" not in p.parts
            and pattern.search(p.read_text())
        ]
        self.assertEqual(offenders, [])


class GoodreadsClientTests(TestCase):
    def _client(self, result):
        session = FakeSession({"goodreads.com": result})
        patcher = patch.object(_http_client, "session", session)
        patcher.start()
        self.addCleanup(patcher.stop)
        return GoodreadsClient(), session

    def test_happy_path(self):
        html = _goodreads_html(_fixture("goodreads_next_data.json"))
        client, session = self._client(_response(200, html))
        info = client.get_book_info("12345")
        assert info is not None
        self.assertEqual(info.title, "Dune")
        self.assertEqual(info.author, "Frank Herbert")
        self.assertEqual(info.isbn, "9780441172719")
        self.assertEqual(info.number_of_pages, 412)
        self.assertEqual(info.language_code, "en")
        self.assertEqual(info.publish_year, 2005)
        self.assertEqual(info.first_publish_year, 1965)
        self.assertIn("timeout", session.calls[0][1])

    def test_missing_keys_give_partial_info(self):
        data = _json.loads(_fixture("goodreads_next_data.json"))
        book = data["props"]["pageProps"]["apolloState"]["Book:kca://book/amzn1.gr.book.v1.x"]
        del book["details"], book["work"], book["primaryContributorEdge"]
        client, _ = self._client(_response(200, _goodreads_html(_json.dumps(data))))
        info = client.get_book_info("12345")
        assert info is not None
        self.assertEqual(info.title, "Dune")
        self.assertIsNone(info.author)
        self.assertIsNone(info.number_of_pages)
        self.assertIsNone(info.publish_year)

    def test_unexpected_pages_return_none(self):
        no_state = _json.dumps({"props": {}})
        other_book = _fixture("goodreads_next_data.json")
        for html in [
            "<html>captcha</html>",
            _goodreads_html("not json"),
            _goodreads_html(no_state),
            _goodreads_html(other_book),  # asked for an id that is not on the page
        ]:
            with self.subTest(html=html[:40]):
                client, _ = self._client(_response(200, html))
                with self.assertLogs("library.populate.goodreads", "WARNING"):
                    self.assertIsNone(client.get_book_info("999"))

    def test_http_errors_and_timeouts_return_none(self):
        for result in [
            _response(404),
            _response(500),
            _requests.Timeout("slow"),
            _requests.ConnectionError("down"),
        ]:
            with self.subTest(result=repr(result)):
                client, _ = self._client(result)
                with self.assertLogs("library.populate.goodreads", "WARNING"):
                    self.assertIsNone(client.get_book_info("12345"))

    def test_empty_id(self):
        self.assertIsNone(GoodreadsClient().get_book_info(None))


class OpenLibraryClientTests(TestCase):
    def _client(self, routes):
        session = FakeSession(routes)
        patcher = patch.object(_http_client, "session", session)
        patcher.start()
        self.addCleanup(patcher.stop)
        return OpenLibraryClient(), session

    def _routes(self, **overrides):
        routes = {
            "/isbn/": _response(200, _fixture("open_library_edition.json")),
            "/works/": _response(200, _fixture("open_library_work.json")),
            "/authors/": _response(200, _fixture("open_library_author.json")),
        }
        routes.update(overrides)
        return routes

    def test_happy_path(self):
        client, session = self._client(self._routes())
        info = client.get_book_info("9780441172719")
        assert info is not None
        self.assertEqual(info.title, "Dune")
        self.assertEqual(info.author, "Frank Herbert")
        self.assertEqual(info.description, "Spice.")
        self.assertEqual(info.publisher, "Ace")
        self.assertEqual(info.publish_year, 2005)
        self.assertEqual(info.first_publish_year, 1965)
        self.assertEqual(info.language_code, "en")
        self.assertEqual(info.goodreads_id, "12345")
        self.assertTrue(all("timeout" in kw for _, kw in session.calls))

    def test_missing_works_does_not_request_none(self):
        edition = _json.loads(_fixture("open_library_edition.json"))
        del edition["works"]
        client, session = self._client(
            self._routes(**{"/isbn/": _response(200, _json.dumps(edition))})
        )
        info = client.get_book_info("1")
        assert info is not None
        self.assertEqual(info.title, "Dune")
        self.assertIsNone(info.author)
        self.assertFalse(any("None" in url for url, _ in session.calls))

    def test_edition_without_title_returns_none(self):
        client, _ = self._client(self._routes(**{"/isbn/": _response(200, "{}")}))
        with self.assertLogs("library.populate.open_library_client", "WARNING"):
            self.assertIsNone(client.get_book_info("1"))

    def test_invalid_json_returns_none(self):
        client, _ = self._client(self._routes(**{"/isbn/": _response(200, "<html>")}))
        with self.assertLogs("library.populate.open_library_client", "WARNING"):
            self.assertIsNone(client.get_book_info("1"))

    def test_edition_http_errors_and_timeouts_return_none(self):
        for result in [
            _response(404),
            _response(503),
            _requests.Timeout("slow"),
        ]:
            with self.subTest(result=repr(result)):
                client, _ = self._client(self._routes(**{"/isbn/": result}))
                with self.assertLogs("library.populate.open_library_client", "WARNING"):
                    self.assertIsNone(client.get_book_info("1"))

    def test_work_and_author_failures_degrade_gracefully(self):
        client, _ = self._client(self._routes(**{"/works/": _response(500)}))
        info = client.get_book_info("1")
        assert info is not None
        self.assertEqual(info.title, "Dune")
        self.assertIsNone(info.description)
        self.assertIsNone(info.author)

        client, _ = self._client(self._routes(**{"/authors/": _requests.Timeout("x")}))
        info = client.get_book_info("1")
        assert info is not None
        self.assertEqual(info.description, "Spice.")
        self.assertIsNone(info.author)

    def test_user_agent_uses_configured_email(self):
        with self.settings(BOOK_INFO_CONTACT_EMAIL="me@example.com"):
            self.assertIn("me@example.com", OpenLibraryClient().headers["User-Agent"])
        with self.settings(BOOK_INFO_CONTACT_EMAIL=""):
            self.assertNotIn("@", OpenLibraryClient().headers["User-Agent"])

    def test_get_year_returns_int(self):
        self.assertEqual(get_year("June 2005"), 2005)
        self.assertIsNone(get_year("n.d."))
        self.assertIsNone(get_year(None))


class DeploymentSettingsTests(unittest.TestCase):
    """Settings are read from the environment; run in a subprocess since they load once."""

    PROD_ENV = dict(
        DJANGO_SECRET_KEY="prod-dummy-key-0123456789-abcdefghijklmnopqrstuvwxyz-ABCDEFGHIJ",
        DJANGO_ALLOWED_HOSTS="example.com, www.example.com",
        DJANGO_CSRF_TRUSTED_ORIGINS="https://example.com",
        DJANGO_BEHIND_PROXY="1",
    )

    def _manage(self, *args, **env):
        import os
        import subprocess
        import sys
        from pathlib import Path

        base = {k: v for k, v in os.environ.items() if not k.startswith(("DJANGO_", "DATABASE_PATH"))}
        return subprocess.run(
            [sys.executable, "manage.py", *args],
            cwd=Path(__file__).resolve().parent.parent,
            env={**base, **env},
            capture_output=True,
            text=True,
        )

    def _setting(self, expression, **env):
        code = f"from django.conf import settings; print(repr(settings.{expression}))"
        result = self._manage("shell", "-c", code, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip().splitlines()[-1]

    def test_production_requires_secret_key(self):
        result = self._manage("check")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_SECRET_KEY", result.stderr)

    def test_production_defaults_are_safe(self):
        self.assertEqual(self._setting("DEBUG", **self.PROD_ENV), "False")
        self.assertEqual(self._setting("ALLOWED_HOSTS", **self.PROD_ENV), "['example.com', 'www.example.com']")
        self.assertEqual(self._setting("CSRF_TRUSTED_ORIGINS", **self.PROD_ENV), "['https://example.com']")
        self.assertEqual(self._setting("SESSION_COOKIE_SECURE", **self.PROD_ENV), "True")
        self.assertEqual(
            self._setting("DATABASES['default']['NAME']", **self.PROD_ENV), "'/var/opt/babylon/db.sqlite3'"
        )

    def test_database_path_from_env(self):
        env = dict(self.PROD_ENV, DATABASE_PATH="/tmp/x.sqlite3")
        self.assertEqual(self._setting("DATABASES['default']['NAME']", **env), "'/tmp/x.sqlite3'")

    def test_database_uses_wal_with_busy_timeout(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(DJANGO_DEVELOPMENT="1", DATABASE_PATH=f"{tmp}/db.sqlite3")
            code = (
                "from django.db import connection as c; cur = c.cursor(); "
                "print(cur.execute('PRAGMA journal_mode').fetchone()[0], "
                "cur.execute('PRAGMA busy_timeout').fetchone()[0], "
                "cur.execute('PRAGMA synchronous').fetchone()[0])"
            )
            result = self._manage("shell", "-c", code, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip().splitlines()[-1], "wal 5000 1")
        self.assertEqual(
            self._setting("DATABASES['default']['OPTIONS']['transaction_mode']", **self.PROD_ENV), "'IMMEDIATE'"
        )

    def test_development_defaults(self):
        self.assertEqual(self._setting("DEBUG", DJANGO_DEVELOPMENT="1"), "True")
        self.assertEqual(self._setting("SESSION_COOKIE_SECURE", DJANGO_DEVELOPMENT="1"), "False")

    def test_check_deploy_is_clean_in_production(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(self.PROD_ENV, DATABASE_PATH=f"{tmp}/db.sqlite3")
            result = self._manage("check", "--deploy", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no issues", result.stdout + result.stderr)


class HealthCheckTests(TestCase):
    def test_healthz_needs_no_login_and_ignores_host(self):
        response = self.client.get("/healthz", HTTP_HOST="unknown.example")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"ok")

    def test_healthz_reports_unavailable_database(self):
        with patch("webapp.middleware.connection.cursor", side_effect=Exception("down")):
            response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 503)

    def test_other_pages_still_require_login(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 302)


class UntrustedImageTests(TestCase):
    """fetch_image / prepare_scan_photo reject hostile URLs and files."""

    @staticmethod
    def _png(size=(4, 4)) -> bytes:
        import io
        from PIL import Image

        out = io.BytesIO()
        Image.new("RGB", size, "red").save(out, "PNG")
        return out.getvalue()

    @staticmethod
    def _response(body=b"", status=200, headers=None, redirect=False):
        from unittest import mock

        response = mock.MagicMock()
        response.status_code = status
        response.is_redirect = redirect
        response.headers = headers or {"Content-Type": "image/png"}
        response.iter_content.return_value = [body[i:i + 100] for i in range(0, len(body), 100)]
        response.__enter__.return_value = response
        return response

    def _fetch(self, url, *responses, host="93.184.216.34"):
        from unittest import mock
        from library.images import fetch

        info = [(2, 1, 6, "", (host, 0))]
        with mock.patch.object(fetch.socket, "getaddrinfo", return_value=info), \
                mock.patch.object(fetch.http_client, "get", side_effect=list(responses)) as get:
            return fetch.fetch_image(url), get

    def test_fetches_a_public_image(self):
        blob = self._png()
        got, _ = self._fetch("https://example.com/a.png", self._response(blob))
        self.assertEqual(got, blob)

    def test_rejects_bad_schemes_and_private_hosts(self):
        from library.images.fetch import ImageRejected

        for url, host in [
            ("file:///etc/passwd", "93.184.216.34"),
            ("ftp://example.com/a.png", "93.184.216.34"),
            ("http://127.0.0.1/a.png", "127.0.0.1"),
            ("http://metadata/a.png", "169.254.169.254"),
            ("http://intranet/a.png", "10.0.0.5"),
            ("http://v6/a.png", "::1"),
        ]:
            with self.subTest(url=url), self.assertRaises(ImageRejected):
                self._fetch(url, self._response(self._png()), host=host)

    def test_rejects_redirect_to_private_host(self):
        from unittest import mock
        from library.images import fetch

        redirect = self._response(status=302, redirect=True, headers={"Location": "http://127.0.0.1/x"})
        infos = iter([[(2, 1, 6, "", ("93.184.216.34", 0))], [(2, 1, 6, "", ("127.0.0.1", 0))]])
        with mock.patch.object(fetch.socket, "getaddrinfo", side_effect=lambda *a: next(infos)), \
                mock.patch.object(fetch.http_client, "get", return_value=redirect) as get:
            with self.assertRaises(fetch.ImageRejected):
                fetch.fetch_image("https://example.com/a.png")
        self.assertEqual(get.call_count, 1)

    def test_rejects_non_image_oversize_and_garbage(self):
        from library.images.fetch import ImageRejected

        cases = {
            "content type": self._response(b"<html>", headers={"Content-Type": "text/html"}),
            "declared size": self._response(headers={"Content-Type": "image/png", "Content-Length": str(10**9)}),
            "streamed size": self._response(b"x" * 5000),
            "not an image": self._response(b"not really a png"),
        }
        for name, response in cases.items():
            from unittest import mock
            from library.images import fetch

            with self.subTest(name), mock.patch.object(fetch, "MAX_IMAGE_BYTES", 1000), \
                    self.assertRaises(ImageRejected):
                info = [(2, 1, 6, "", ("93.184.216.34", 0))]
                with mock.patch.object(fetch.socket, "getaddrinfo", return_value=info), \
                        mock.patch.object(fetch.http_client, "get", return_value=response):
                    fetch.fetch_image("https://example.com/a.png", max_bytes=1000)

    def test_rejects_too_many_pixels(self):
        from unittest import mock
        from library.images import fetch

        with mock.patch.object(fetch, "MAX_IMAGE_PIXELS", 10), self.assertRaises(fetch.ImageRejected):
            fetch._verify(self._png((4, 4)))

    def test_prepare_scan_photo_downscales_and_rejects_non_images(self):
        import io
        from PIL import Image
        from library.images.fetch import ImageRejected, prepare_scan_photo

        blob, content_type = prepare_scan_photo(self._png((3000, 100)))
        self.assertEqual(content_type, "image/jpeg")
        with Image.open(io.BytesIO(blob)) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertEqual(img.size[0], 2000)
        with self.assertRaises(ImageRejected):
            prepare_scan_photo(b"hello")


class TestBookCreation(TestCase):
    PATCH = "library.services.book_creation."

    def _create(self, data, **options):
        from library.services.book_creation import CreationOptions, create_book

        notifier = Mock()
        with patch("library.models.Book.save", autospec=True, side_effect=self._save):
            return create_book(data, CreationOptions(**options), notifier)

    @staticmethod
    def _save(book, *args, **kwargs):
        from django.db.models import Model

        Model.save(book)

    def test_without_api_key_saves_book_with_warning(self):
        with patch.dict("os.environ", {}, clear=True):
            result = self._create({"title": "T", "author": "A"}, improve_description=True)
        self.assertIsNotNone(result.book.pk)
        self.assertTrue(any("OPENAI_API_KEY" in w for w in result.warnings))

    def test_every_external_call_failing_still_saves(self):
        from library.models import Book

        with patch.dict("os.environ", {"OPENAI_API_KEY": "x"}), \
                patch(self.PATCH + "BookInfoProvider") as provider, \
                patch(self.PATCH + "DescriptionImprover") as improver, \
                patch(self.PATCH + "find_works", return_value=([], "Works lookup failed.")):
            provider.return_value.get_book_info.side_effect = KeyError("x")
            improver.return_value.improve_description.side_effect = RuntimeError("boom")
            result = self._create(
                {"title": "T", "author": "A", "isbn": "9780306406157"},
                collect_missing_attributes=True,
                improve_description=True,
                collect_works=True,
            )
        self.assertTrue(Book.objects.filter(pk=result.book.pk).exists())
        self.assertEqual(len(result.warnings), 3)

    def test_scrape_failure_without_title_raises(self):
        from library.services.book_creation import BookInfoNotFound

        with patch(self.PATCH + "BookInfoProvider") as provider:
            provider.return_value.get_book_info.return_value = None
            with self.assertRaises(BookInfoNotFound):
                self._create({"isbn": "9780306406157"}, collect_missing_attributes=True)

    def test_form_values_win_over_scraped_and_works_bulk_created(self):
        info = Mock()
        info.as_dict.return_value = {"title": "Scraped", "author": "Scraped Author"}
        candidate = Mock(number_of_pages=10)
        candidate.title = "Story"
        with patch(self.PATCH + "BookInfoProvider") as provider, \
                patch(self.PATCH + "find_works", return_value=([candidate], None)):
            provider.return_value.get_book_info.return_value = info
            result = self._create(
                {"title": "Mine", "isbn": "9780306406157"},
                collect_missing_attributes=True,
                collect_works=True,
            )
        self.assertEqual((result.book.title, result.book.author), ("Mine", "Scraped Author"))
        self.assertEqual(list(result.book.works.values_list("title", "number_of_pages")), [("Story", 10)])

    def test_view_rejects_other_methods_and_disables_improve_without_key(self):
        from library.forms import NewBookForm

        get_user_model().objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        self.assertEqual(self.client.put(reverse("library:book_new")).status_code, 405)
        with patch.dict("os.environ", {}, clear=True):
            self.assertTrue(NewBookForm().fields["improve_description"].disabled)


class DatabaseBackupTests(unittest.TestCase):
    def setUp(self):
        import sqlite3
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.src = self.tmp / "db.sqlite3"
        conn = sqlite3.connect(self.src)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        conn.executemany("INSERT INTO t (v) VALUES (?)", [("a",), ("b",), ("c",)])
        conn.commit()
        conn.close()

    def test_backup_restore_roundtrip_passes_integrity_check(self):
        import sqlite3

        from library.services import database_backup as db

        backup = db.create_backup(self.src, self.tmp / "backups")
        self.assertEqual(db.integrity_check(backup), [])
        self.src.write_bytes(b"garbage" * 100)  # simulate a corrupted database
        self.assertNotEqual(db.integrity_check(self.src), [])
        moved = db.restore_backup(backup, self.src)
        assert moved is not None
        self.assertEqual(moved.name, "db.sqlite3.before-restore")
        self.assertEqual(db.integrity_check(self.src), [])
        conn = sqlite3.connect(self.src)
        self.assertEqual(conn.execute("SELECT count(*) FROM t").fetchone()[0], 3)
        conn.close()

    def test_prunes_old_backups(self):
        from library.services import database_backup as db

        backups = self.tmp / "b"
        backups.mkdir()
        for name in ("db-20200101-000000.sqlite3", "db-20200102-000000.sqlite3"):
            (backups / name).write_bytes(b"x")
        new = db.create_backup(self.src, backups, keep=2)
        self.assertEqual(db.list_backups(backups)[-1].name, new.name)
        self.assertEqual(len(db.list_backups(backups)), 2)

    def test_restore_rejects_corrupt_backup_and_keeps_database(self):
        from library.services import database_backup as db

        bad = self.tmp / "bad.sqlite3"
        bad.write_bytes(b"not a database" * 100)
        with self.assertRaises(db.BackupError):
            db.restore_backup(bad, self.src)
        self.assertEqual(db.integrity_check(self.src), [])

    def test_commands(self):
        from io import StringIO

        from django.core.management import CommandError, call_command

        conf = {"DATABASE_PATH": str(self.src), "BACKUP_DIR": str(self.tmp / "b"), "BACKUP_KEEP": 3}
        with override_settings(**conf):
            call_command("backup_database", stdout=StringIO())
            backup = next((self.tmp / "b").glob("db-*.sqlite3"))
            call_command("check_database", str(backup), stdout=StringIO())
            with self.assertRaises(CommandError):
                call_command("restore_database", str(backup))  # needs --yes
            call_command("restore_database", str(backup), "--yes", stdout=StringIO())
            call_command("check_database", stdout=StringIO())


class TestBookListQueryBudget(TestCase):
    """The listing runs a constant number of queries and never loads image blobs."""

    def setUp(self):
        import io
        from PIL import Image
        from library.models import Book, ImageData, Review

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        buf = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(buf, "PNG")
        for i in range(12):
            book = Book(title=f"Book {i}", author="A", isbn=str(i), purchase_date=date(2020, 1, 1))
            book.save()
            if i % 2:
                ImageData.objects.create(book=book, original_image_blob=buf.getvalue())
            if i % 3 == 0:
                Review.objects.create(book=book, rating=4, date_read=date(2021, 1, 1))
                Review.objects.create(book=book, rating=5, date_read=date(2022, 1, 1))

    def _queries(self, url):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response, [q["sql"] for q in ctx]

    def test_listing_query_count_is_small_and_constant(self):
        from library.models import Book

        _, queries = self._queries(reverse("library:book_list"))
        # session + user, count, books, list-assignment prefetch (5 for the books)
        # and the filter chips / list menu (4 constant page-chrome queries)
        self.assertLessEqual(len(queries), 9, queries)
        for i in range(12, 20):
            Book(title=f"Book {i}", author="A").save()
        _, more = self._queries(reverse("library:book_list"))
        self.assertEqual(len(queries), len(more))

    def test_listing_loads_no_image_blobs(self):
        response, queries = self._queries(reverse("library:book_list"))
        self.assertFalse([q for q in queries if "original_image_blob" in q or "thumbnail_image_blob" in q])
        self.assertContains(response, "/thumbnail?v=")
        self.assertContains(response, "⭑⭑⭑⭑")


class TestSemanticRecommender(TestCase):
    def setUp(self):
        from library.models import Book

        self.user = get_user_model().objects.create_user("rec", password="x")
        self.client.force_login(self.user)
        self.books = {}
        for name in "abcd":
            book = Book(title=name, author="X")
            book.save()
            self.books[name] = book

    def embed(self, name, values):
        from library.models import BookEmbedding

        emb = BookEmbedding(book=self.books[name], model_version="t")
        emb.set_vector(values)
        emb.save()
        return emb

    def embed_all(self):
        self.embed("a", [1, 0, 0])
        self.embed("b", [0.9, 0.1, 0])
        self.embed("c", [0, 1, 0])
        self.embed("d", [-1, 0, 0])

    def test_cosine_similarity_edge_cases(self):
        from library.services.semantic_recommender import cosine_similarity

        self.assertAlmostEqual(cosine_similarity([1, 2, 3], [2, 4, 6]), 1.0)
        self.assertAlmostEqual(cosine_similarity([1, 0], [0, 1]), 0.0)
        self.assertAlmostEqual(cosine_similarity([1, 0], [-1, 0]), -1.0)
        self.assertEqual(cosine_similarity([0, 0], [1, 1]), 0.0)
        self.assertEqual(cosine_similarity([0, 0], [0, 0]), 0.0)
        with self.assertRaises(ValueError):
            cosine_similarity([1], [1, 2])

    def test_vectors_are_stored_normalised_float32(self):
        from library.models import BookEmbedding

        emb = self.embed("a", [3, 4])
        emb.refresh_from_db()
        self.assertEqual(len(bytes(emb.vector)), 8)
        self.assertAlmostEqual(float(sum(emb.embedding_vector**2)), 1.0, places=5)
        zero = BookEmbedding(book=self.books["b"], model_version="t")
        zero.set_vector([0, 0])
        self.assertEqual(list(zero.embedding_vector), [0.0, 0.0])

    def test_similar_books_ranked_and_excludes_self(self):
        from library.services.semantic_recommender import SemanticRecommender

        self.embed_all()
        found = SemanticRecommender().find_similar_books(self.books["a"], limit=2)
        self.assertEqual([b.title for b, _ in found], ["b", "c"])
        self.assertGreater(found[0][1], 0.99)

    def test_book_without_embedding_has_no_similar_books(self):
        from library.services.semantic_recommender import SemanticRecommender

        self.embed("b", [1, 0])
        rec = SemanticRecommender()
        self.assertEqual(rec.find_similar_books(self.books["a"]), [])
        self.assertEqual(rec.generate_recommendations(self.books["a"]), [])

    def test_mismatched_dimensions_are_skipped(self):
        from library.services.semantic_recommender import SemanticRecommender

        self.embed("a", [1, 0, 0])
        self.embed("b", [1, 0])
        self.assertEqual(SemanticRecommender().find_similar_books(self.books["a"]), [])

    def test_generate_stores_recommendations_above_threshold(self):
        from library.models import BookRecommendation
        from library.services.semantic_recommender import SemanticRecommender

        self.embed_all()
        rec = SemanticRecommender()
        rec.generate_recommendations(self.books["a"])
        rec.generate_recommendations(self.books["a"])  # replaces, no duplicates
        stored = BookRecommendation.objects.filter(source_book=self.books["a"])
        self.assertEqual([r.recommended_book.title for r in stored.order_by("-similarity_score")], ["b"])
        self.assertEqual(stored.first().recommendation_type, BookRecommendation.Type.SEMANTIC)

    def test_stale_detection_ignores_other_books(self):
        from library.services.semantic_recommender import SemanticRecommender

        self.embed_all()
        rec = SemanticRecommender()
        self.assertTrue(rec.needs_recommendation_update(self.books["a"]))
        rec.generate_recommendations(self.books["a"])
        self.assertFalse(rec.needs_recommendation_update(self.books["a"]))
        # Editing an unrelated book does not make it stale
        other = self.books["c"]
        other.title = "changed"
        other.save()
        self.assertFalse(rec.needs_recommendation_update(self.books["a"]))
        # Its own embedding changing does
        emb = self.books["a"].embedding
        emb.set_vector([0, 0, 1])
        emb.save()
        self.assertTrue(rec.needs_recommendation_update(self.books["a"]))
        # No embedding: nothing to do
        self.assertFalse(rec.needs_recommendation_update(Book_without_embedding()))

    def test_book_page_does_no_writes_and_no_similarity_computation(self):
        from library.models import BookRecommendation
        from library.services.semantic_recommender import SemanticRecommender

        self.embed_all()
        with patch.object(SemanticRecommender, "_similarities") as sim:
            for url in (
                reverse("library:book_detail", args=(self.books["a"].pk,)),
                reverse("library:book_recommendations", args=(self.books["a"].pk,)),
            ):
                self.assertEqual(self.client.get(url).status_code, 200)
            sim.assert_not_called()
        self.assertEqual(BookRecommendation.objects.count(), 0)

    def test_embedding_change_regenerates_recommendations(self):
        from library.models import BookRecommendation
        from library.services.book_embedder import BookEmbedder

        self.embed("b", [1, 0, 0])
        embedder = BookEmbedder(api_key="k")
        embedder.client = Mock()
        embedder.client.embeddings.create.return_value.data = [Mock(embedding=[0.9, 0.1, 0])]
        embedder.generate_embedding(self.books["a"])
        self.assertEqual(embedder.client.embeddings.create.call_count, 1)
        self.assertEqual(
            list(BookRecommendation.objects.filter(source_book=self.books["a"]).values_list("recommended_book__title", flat=True)),
            ["b"],
        )
        # Same embedded text: no new API call
        embedder.generate_embedding(self.books["a"])
        self.assertEqual(embedder.client.embeddings.create.call_count, 1)

    def test_list_change_refreshes_embedding(self):
        from library.services import lists

        lst = lists.create_list("Fantasy")
        with patch("library.services.book_embedder.BookEmbedder") as embedder_cls:
            lists.add_books(lst, [self.books["a"].pk, self.books["b"].pk])
            lists.remove_book(lst, self.books["a"].pk)
        generate = embedder_cls.return_value.generate_embedding
        self.assertEqual([c.args[0].title for c in generate.call_args_list], ["a", "b", "a"])


def Book_without_embedding():
    from library.models import Book

    book = Book(title="n", author="n")
    book.save()
    return book


class TestBulkWrites(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("bw", password="p"))

    def _book(self, title="Book"):
        from library.models import Book

        book = Book(title=title, author="Author", description="")
        book.save()
        return book

    def test_add_books_query_count_is_constant(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from library.services import lists

        def run(n):
            list_ = lists.create_list(f"L{n}")
            ids = [self._book(f"B{n}-{i}").id for i in range(n)]
            with CaptureQueriesContext(connection) as ctx:
                with patch.object(lists, "refresh_embeddings"):
                    lists.add_books(list_, ids)
            return len(ctx), [a.book_id for a in list_.ordered_assignments()], ids

        small, order_small, ids_small = run(2)
        big, order_big, ids_big = run(12)
        self.assertEqual(small, big)
        self.assertLessEqual(big, 5)
        self.assertEqual(order_small, ids_small)
        self.assertEqual(order_big, ids_big)

    def test_add_books_ignores_duplicate_ids(self):
        from library.services import lists

        list_ = lists.create_list("Dups")
        book = self._book()
        with patch.object(lists, "refresh_embeddings"):
            self.assertEqual(lists.add_books(list_, [book.id, book.id]), 1)

    def test_works_import_orders_updates_and_is_constant_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from library.models import Work

        book = self._book()
        old = Work.objects.create(book=book, title="Old", position=0)
        keep = Work.objects.create(book=book, title="Keep", position=1, number_of_pages=5)
        titles = ["Keep", "New A", "New B", "keep", "New C", "New D"]
        data = {
            "title": titles,
            "pages": ["10", "1", "2", "", "3", "4"],
            "selected": [str(i) for i in range(len(titles))],
        }
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.post(reverse("library:works_import", args=(book.pk,)), data)
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(len(ctx), 12)
        works = list(book.works.all())
        self.assertEqual(
            [w.title for w in works], ["Keep", "New A", "New B", "New C", "New D", "Old"]
        )
        self.assertEqual([w.position for w in works], list(range(6)))
        keep.refresh_from_db()
        self.assertEqual(keep.number_of_pages, 10)
        old.refresh_from_db()
        self.assertEqual(old.position, 5)

    def test_works_import_is_atomic(self):
        from library.models import Work

        book = self._book()
        Work.objects.create(book=book, title="Old")
        data = {"title": ["New"], "pages": [""], "selected": ["0"]}
        with patch("library.views.Work.objects.bulk_update", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("library:works_import", args=(book.pk,)), data)
        self.assertEqual([w.title for w in book.works.all()], ["Old"])

    def test_work_add_positions_after_last(self):
        book = self._book()
        url = reverse("library:work_add", args=(book.pk,))
        for title in ("A", "B"):
            self.client.post(url, {"title": title})
        self.assertEqual([(w.title, w.position) for w in book.works.all()], [("A", 0), ("B", 1)])

    def test_generate_embeddings_cursor_visits_each_book_once(self):
        from django.core.management import call_command

        books = [self._book(f"E{i}") for i in range(5)]
        seen = []

        class FakeEmbedder:
            model_version = "m"

            def __init__(self, api_key=None):
                pass

            def generate_embeddings_batch(self, batch):
                from library.models import BookEmbedding

                for book in batch:
                    seen.append(book.pk)
                    emb = BookEmbedding(book=book, model_version="m")
                    emb.set_vector([1.0, 0.0])
                    emb.save()
                return len(batch)

        with patch("library.management.commands.generate_embeddings.BookEmbedder", FakeEmbedder):
            call_command("generate_embeddings", batch_size=2, stdout=Mock())
        self.assertEqual(seen, sorted(b.pk for b in books))


class NoRemoteScriptsTests(unittest.TestCase):
    """Front-end libraries are vendored (see static/library/js/VERSIONS.md), never loaded from a CDN."""

    def test_templates_load_no_remote_scripts(self):
        import re
        from pathlib import Path

        templates = Path(__file__).parent / "templates"
        remote = re.compile(r"<(?:script|link)\b[^>]*\b(?:src|href)=[\"']?(?:https?:)?//", re.I)
        offenders = [
            str(path.relative_to(templates))
            for path in templates.rglob("*.html")
            if remote.search(path.read_text())
        ]
        self.assertEqual(offenders, [])


class BookNewPageAssetsTests(TestCase):
    def test_add_page_renders_with_vendored_scanner(self):
        get_user_model().objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        response = self.client.get(reverse("library:book_new"))
        self.assertContains(response, "library/js/zxing-library.min.js")


class TestBookSaveHasNoSideEffects(TestCase):
    """Saving a book never touches the network; cover and embedding work is explicit."""

    def test_plain_save_makes_no_network_calls(self):
        from library.models import Book

        book = Book(title="T", author="A", image_link="https://example.com/c.jpg")
        with patch("requests.get") as get, patch("library.images.fetch.fetch_image") as fetch, \
                patch("library.services.book_embedder.BookEmbedder") as embedder:
            book.save()
            book.title = "T2"
            book.save()
        get.assert_not_called()
        fetch.assert_not_called()
        embedder.assert_not_called()

    def test_refresh_cover_downloads_once_for_thumbnail_and_border_color(self):
        import io

        from PIL import Image

        from library.models import Book, ImageData
        from library.services.book_images import refresh_cover

        buf = io.BytesIO()
        Image.new("RGB", (20, 20), (255, 0, 0)).save(buf, format="PNG")
        book = Book(title="T", author="A", image_link="https://example.com/c.png")
        book.save()
        with patch("library.services.book_images.fetch_image", return_value=buf.getvalue()) as fetch:
            self.assertTrue(refresh_cover(book))
        fetch.assert_called_once()
        self.assertTrue(ImageData.objects.filter(book=book).exists())
        self.assertEqual(Book.objects.get(pk=book.pk).image_border_color, "ff0000")

    def test_refresh_cover_failure_is_logged_not_raised(self):
        from library.models import Book, ImageData
        from library.services.book_images import refresh_cover

        book = Book(title="T", author="A", image_link="https://example.com/c.png")
        book.save()
        with patch("library.services.book_images.fetch_image", side_effect=OSError("down")):
            with self.assertLogs("library.services.book_images", "ERROR"):
                self.assertFalse(refresh_cover(book))
        self.assertFalse(ImageData.objects.filter(book=book).exists())
