import logging
import re
import typing as t

import requests
from bs4 import BeautifulSoup
from django.conf import settings

from .. import http_client
from .models import BookInfo, ParseError, to_language_code

logger = logging.getLogger(__name__)

JSON = dict[str, t.Any]


class OpenLibraryClient:
    base_url = "https://openlibrary.org"

    def __init__(self) -> None:
        user_agent = "homeLibraryValuation"
        email = getattr(settings, "BOOK_INFO_CONTACT_EMAIL", "")
        if email:
            user_agent += f" {email}"
        self.headers = {"User-Agent": user_agent}

    def _do_request(self, key: str) -> JSON:
        """GET `key` as JSON. Raises requests.RequestException or ParseError."""
        res = http_client.get(f"{self.base_url}{key}.json", headers=self.headers)
        try:
            data = res.json()
        except ValueError as e:
            raise ParseError(f"{key}: response is not JSON") from e
        if not isinstance(data, dict):
            raise ParseError(f"{key}: expected a JSON object")
        return data

    def get_book_info(self, isbn: str) -> t.Optional[BookInfo]:
        try:
            return self._get_book_info(isbn)
        except requests.RequestException as e:
            logger.warning("Open Library request failed for ISBN %s: %s", isbn, e)
        except ParseError as e:
            logger.warning("Open Library ISBN %s: unexpected response: %s", isbn, e)
        return None

    def _get_book_info(self, isbn: str) -> BookInfo:
        book_info = self._do_request(f"/isbn/{isbn}")

        title = book_info.get("title")
        if not title:
            raise ParseError("edition has no title")

        work_key = next(
            (
                el["key"]
                for el in book_info.get("works") or []
                if isinstance(el, dict) and el.get("key")
            ),
            None,
        )
        work_info: JSON = {}
        if work_key:
            try:
                work_info = self._do_request(work_key)
            except (requests.RequestException, ParseError) as e:
                logger.warning("Open Library work %s unavailable: %s", work_key, e)

        return BookInfo(
            isbn=isbn,
            title=title,
            description=self.parse_description(work_info=work_info),
            author=self.get_author(work_info=work_info),
            publisher=next(iter(book_info.get("publishers") or []), None),
            publish_year=get_year(book_info.get("publish_date")),
            language_code=self.parse_language_code(book_info),
            number_of_pages=book_info.get("number_of_pages", None),
            first_publish_year=get_year(work_info.get("first_publish_date", None)),
            goodreads_id=self.parse_goodreads_id(book_info=book_info),
        )

    def get_author(self, work_info: JSON) -> t.Optional[str]:
        author_key = next(
            (
                el["author"]["key"]
                for el in work_info.get("authors") or []
                if get_author_key(el) == "/type/author_role"
                and isinstance(el.get("author"), dict)
                and el["author"].get("key")
            ),
            None,
        )

        if not author_key:
            return None

        try:
            return self._do_request(author_key).get("name")
        except (requests.RequestException, ParseError) as e:
            logger.warning("Open Library author %s unavailable: %s", author_key, e)
            return None

    @staticmethod
    def parse_description(work_info: JSON) -> t.Optional[str]:
        description = work_info.get("description", None)
        if isinstance(description, dict):
            description = description.get("value", None)

        if description and isinstance(description, str):
            return BeautifulSoup(description, "html.parser").text.strip()
        return None

    @staticmethod
    def parse_goodreads_id(book_info: JSON) -> t.Optional[str]:
        goodreads_id = (book_info.get("identifiers") or {}).get("goodreads")

        if isinstance(goodreads_id, list):
            goodreads_id = next(iter(goodreads_id), None)

        return goodreads_id

    @staticmethod
    def parse_language_code(book_info: JSON) -> t.Optional[str]:
        language = next(
            (
                el["key"]
                for el in book_info.get("languages") or []
                if isinstance(el, dict) and el.get("key")
            ),
            None,
        )
        return to_language_code(language) if language else None


def get_year(s: t.Optional[str]) -> t.Optional[int]:
    if not s:
        return None
    res = re.findall(r"[12][0-9]{3}", s)
    if res:
        return int(res[0])
    return None


def get_author_key(el: t.Any) -> t.Any:
    for k in ["type", "key"]:
        if isinstance(el, dict):
            el = el.get(k, None)
        else:
            return el
    return el
