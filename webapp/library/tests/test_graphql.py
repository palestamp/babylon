from datetime import date
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import Client
from django.test import TestCase
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from library.models import ApiToken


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
            b.save(image_link_changed=False, generate_embedding=False)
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
            b.save(image_link_changed=False, generate_embedding=False)
            Review.objects.create(book=b, rating=3, date_read=date(2022, 1, 1))
        with self.assertNumQueries(6):
            resp = self.post(self.QUERY % "")
        self.assertNotIn("errors", resp.json())


class TestGraphQLQueries(TestCase):
    def setUp(self):
        from library.models import Book, List, Review, Work

        self.books = []
        for i, title in enumerate(["Alpha", "Beta", "Gamma"]):
            b = Book(title=title, author="Au", purchase_date=date(2020, 1, 1))
            b.save(image_link_changed=False, generate_embedding=False)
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
