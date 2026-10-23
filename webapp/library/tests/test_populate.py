import json as _json
import re as _re
import requests as _requests
from django.test import TestCase
from library import http_client as _http_client
from library.populate.goodreads import GoodreadsClient
from library.populate.open_library_client import OpenLibraryClient
from library.populate.open_library_client import get_year
from pathlib import Path as _Path
from unittest.mock import patch
from library.tests.factories import _fixture, _response, _goodreads_html, FakeSession


class HttpHelperTests(TestCase):
    def test_get_passes_default_timeout_and_raises_for_status(self):
        session = FakeSession({"ok": _response(200, "x"), "bad": _response(503)})
        with patch.object(_http_client, "session", session):
            self.assertEqual(_http_client.get("https://h/ok").text, "x")
            with self.assertRaises(_requests.HTTPError):
                _http_client.get("https://h/bad")
        self.assertEqual(session.calls[0][1]["timeout"], _http_client.DEFAULT_TIMEOUT)

    def test_no_outbound_call_bypasses_helper(self):
        root = _Path(__file__).resolve().parent.parent
        pattern = _re.compile(r"\brequests\.(get|post|put|delete|head|request)\(|session\.get\(")
        offenders = [
            str(p.relative_to(root))
            for p in root.rglob("*.py")
            if p.name != "http_client.py"
            and "tests" not in p.parts
            and "test_browser" not in p.parts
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
