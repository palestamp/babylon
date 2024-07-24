import re
import http
import logging

import requests
from bs4 import BeautifulSoup

from .models import BookInfo, to_language_code
from .proxies import ProxyRotator

# logging.basicConfig(filename="app.log", level=logging.DEBUG)
# logger = logging.getLogger(__name__)
# http.client.HTTPConnection.debuglevel = 1


# def print_to_log(*args):
#     logger.debug(" ".join(args))


# setattr(http.client, "print", print_to_log)


class OpenLibraryClient:
    def __init__(self):
        self.headers = {"User-Agent": "homeLibraryValuation palestamp@gmail.com"}

    def _do_request(self, key):
        res = requests.get(
            url=f"https://openlibrary.org{key}.json",
            headers=self.headers,
        )

        return res

    def get_book_info(self, isbn):
        resp = self._do_request(key=f"/isbn/{isbn}")
        if resp.status_code >= 400:
            return None

        book_info = resp.json()

        work_key = next((el["key"] for el in book_info["works"]), None)
        work_info = self._do_request(work_key).json()

        return BookInfo(
            isbn=isbn,
            title=book_info["title"],
            description=self.parse_description(work_info=work_info),
            author=self.get_author(work_info=work_info),
            publisher=next(iter(book_info.get("publishers", [])), None),
            publish_year=get_year(book_info.get("publish_date")),
            language_code=self.parse_language_code(book_info),
            number_of_pages=book_info.get("number_of_pages", None),
            first_publish_year=get_year(work_info.get("first_publish_date", None)),
            goodreads_id=self.parse_goodreads_id(book_info=book_info),
        )

    def get_author(self, work_info):
        author_key = next(
            (
                el["author"]["key"]
                for el in work_info.get("authors", [])
                if get_author_key(el) == "/type/author_role"
            ),
            None,
        )

        if not author_key:
            return None

        author_info = self._do_request(author_key).json()
        return author_info["name"]

    @staticmethod
    def parse_description(work_info):
        description = work_info.get("description", None)
        if isinstance(description, dict):
            description = description.get("value", None)

        if description:
            description = BeautifulSoup(description, "html.parser").text.strip()
        return description

    @staticmethod
    def parse_goodreads_id(book_info):
        goodreads_id = next(
            (
                v
                for k, v in book_info.get("identifiers", {}).items()
                if k == "goodreads"
            ),
            None,
        )

        if isinstance(goodreads_id, list):
            goodreads_id = next(iter(goodreads_id), None)

        return goodreads_id

    @staticmethod
    def parse_language_code(book_info):
        language = next((el["key"] for el in book_info.get("languages", [])), None)
        return to_language_code(language) if language else None


def get_year(s):
    if not s:
        return None
    res = re.findall(r"[12][0-9]{3}", s)
    if res:
        return res[0]
    return None


def get_author_key(el):
    for k in ["type", "key"]:
        if isinstance(el, dict):
            el = el.get(k, None)
        else:
            return el
    return el
