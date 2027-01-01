from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from library.models import ApiToken
from library.tests.factories import make_review, owner


class TestGraphQL(TestCase):
    QUERY = '{ books(search: "%s") { title isOwned isSold averageRating reviews { rating } works { title } lists { slug } } }'

    def setUp(self):
        from library.models import Book, List, Review, Work

        self.user = get_user_model().objects.create_superuser("u", password="p")  # the reader of what follows
        self.owned = Book(title="Owned", author="A", purchase_date=date(2020, 1, 1))
        self.sold = Book(
            title="Sold",
            author="B",
            purchase_date=date(2020, 1, 1),
            sale_date=date(2021, 1, 1),
            sale_price=100,
        )
        for b in (self.owned, self.sold):
            b.save()
        Review.objects.create(book=self.owned, rating=4, date_read=date(2022, 1, 1), user=owner())
        Review.objects.create(book=self.owned, rating=2, date_read=date(2023, 1, 1), user=owner())
        Work.objects.create(book=self.owned, title="W")
        lst = List.objects.create(name="Fav", user=owner())
        lst.assignments.create(book=self.owned)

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
        key = next(line for line in out.getvalue().splitlines() if line.startswith("Token: "))[7:]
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


class TestGraphQLQueries(TestCase):
    def setUp(self):
        from library.models import Book, List, Review, Work

        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))  # the reader
        self.books = []
        for title in ["Alpha", "Beta", "Gamma"]:
            b = Book(title=title, author="Au", purchase_date=date(2020, 1, 1))
            b.save()
            self.books.append(b)
        self.alpha = self.books[0]
        self.review = Review.objects.create(book=self.alpha, rating=5, date_read=date(2022, 1, 1), user=owner())
        self.work = Work.objects.create(book=self.alpha, title="W1")
        Work.objects.create(book=self.books[1], title="W2")
        self.list = List.objects.create(name="Fav", user=owner())
        self.list.assignments.create(book=self.alpha)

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
        data = self.run_query(f"{{ book(id: {self.alpha.pk}) {{ title author isRead }} }}")
        self.assertEqual(data["book"], {"title": "Alpha", "author": "Au", "isRead": True})

    def test_book_missing_returns_null(self):
        self.assertIsNone(self.run_query("{ book(id: 99999) { title } }")["book"])

    def test_reviews_filtered_by_book(self):
        data = self.run_query(f"{{ reviews(bookId: {self.alpha.pk}) {{ rating book {{ title }} }} }}")
        self.assertEqual(data["reviews"], [{"rating": 5, "book": {"title": "Alpha"}}])
        self.assertEqual(self.run_query(f"{{ reviews(bookId: {self.books[1].pk}) {{ id }} }}")["reviews"], [])

    def test_works_filtered_by_book(self):
        self.assertEqual(len(self.run_query("{ works { id } }")["works"]), 2)
        data = self.run_query(f"{{ works(bookId: {self.alpha.pk}) {{ title }} }}")
        self.assertEqual(data["works"], [{"title": "W1"}])

    def test_lists_and_list_by_slug(self):
        self.assertEqual(self.run_query("{ lists { slug } }")["lists"], [{"slug": "fav"}])
        data = self.run_query('{ list(slug: "fav") { name books { title } } }')
        self.assertEqual(data["list"], {"name": "Fav", "books": [{"title": "Alpha"}]})
        self.assertIsNone(self.run_query('{ list(slug: "nope") { name } }')["list"])

    def test_the_books_of_a_list_are_in_its_order_with_ones_own_reading(self):
        from library.models import List
        from library.services import lists

        gamma = self.books[2]
        make_review(gamma, date_read=date(2023, 1, 1), user=get_user_model().objects.create_user("other"))
        lists.add_books(self.list, [self.books[1].pk, gamma.pk])
        lists.move_book(self.list, gamma.pk, after_id=None, before_id=self.alpha.pk)
        List.objects.create(name="Empty", user=owner())
        fields = "slug books { title isRead imageUrl works { title } }"

        with CaptureQueriesContext(connection) as queries:
            fav, empty = self.run_query(f"{{ lists {{ {fields} }} }}")["lists"]
        self.assertEqual(
            [(b["title"], b["isRead"]) for b in fav["books"]], [("Gamma", False), ("Alpha", True), ("Beta", False)]
        )
        self.assertEqual(fav["books"][1]["works"], [{"title": "W1"}])
        self.assertEqual(empty["books"], [])
        self.assertFalse([q for q in queries if "blob" in q["sql"]])
        self.assertEqual(self.run_query(f'{{ list(slug: "fav") {{ {fields} }} }}')["list"], fav)

    def test_a_list_asked_for_twice_under_two_names(self):
        data = self.run_query("{ lists { a: books { title } b: books { isRead } } }")
        self.assertEqual(data["lists"], [{"a": [{"title": "Alpha"}], "b": [{"isRead": True}]}])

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
            json.dumps({"query": "mutation { deleteBook(id: 1) { id } }"}),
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
            self.assertEqual(self.run_query(f"{{ {field}(limit: 0) {{ id }} }}")[field], [])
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

        client = Client(enforce_csrf_checks=True)
        client.force_login(get_user_model().objects.get(username="u"))
        with override_settings(DEBUG=False):
            resp = client.post(
                reverse("library:graphql"),
                '{"query": "{ lists { slug } }"}',
                content_type="application/json",
            )
        self.assertEqual(resp.status_code, 403)

    def test_graphiql_posts_without_a_csrf_token_in_development(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(get_user_model().objects.get(username="u"))
        with override_settings(DEBUG=True):
            resp = client.post(
                reverse("library:graphql"), '{"query": "{ lists { slug } }"}', content_type="application/json"
            )
        self.assertEqual(resp.status_code, 200)

    def test_token_post_skips_csrf(self):
        _, key = ApiToken.issue(get_user_model().objects.get(username="u"))
        with override_settings(DEBUG=False):
            resp = Client(enforce_csrf_checks=True).post(
                reverse("library:graphql"),
                '{"query": "{ lists { slug } }"}',
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Token {key}",
            )
        self.assertEqual(resp.status_code, 200)
