import re
import http
import logging

import requests
from bs4 import BeautifulSoup

from .models import BookInfo, to_language_code
from .proxies import ProxyRotator

logging.basicConfig(filename="app.log", level=logging.DEBUG)
logger = logging.getLogger(__name__)
http.client.HTTPConnection.debuglevel = 1


def print_to_log(*args):
    logger.debug(" ".join(args))


http.client.print = print_to_log


class OpenLibraryClient:
    def __init__(self):
        self.headers = {
            "User-Agent": "homeLibraasdryValuation palestaasdasdmp@gmail.com"
        }
        self.proxy_rotator = ProxyRotator()
        self.proxies = None  # {"http": self.proxy_rotator.get_working()}

    def _do_request(self, key):
        attempts = 10
        while attempts > 0:
            attempts -= 1
            res = requests.get(
                url=f"https://openlibrary.org{key}.json",
                proxies=self.proxies,
                headers=self.headers,
            )

            if res.status_code >= 400:
                print(res.text)
                self.proxy_rotator.invalidate()
                self.proxies = {"http": self.proxy_rotator.get_working()}
                continue

            return res

    def get_book_info(self, isbn):
        resp = self._do_request(key=f"/isbn/{isbn}")
        if resp.status_code >= 400:
            return None

        book_info = resp.json()

        work_key = next((el["key"] for el in book_info["works"]), None)
        print("work_key", work_key)
        work_info = self._do_request(work_key).json()
        print("work_info", work_info)

        author_key = next(
            (
                el["author"]["key"]
                for el in work_info.get("authors", [])
                if get_author_key(el) == "/type/author_role"
            ),
            None,
        )
        author = None
        if author_key:
            author_info = self._do_request(author_key).json()
            author = author_info["name"]

        language = next((el["key"] for el in book_info.get("languages", [])), None)

        description = work_info.get("description", None)
        if isinstance(description, dict):
            description = description.get("value", None)

        if description:
            print(description)
            description = BeautifulSoup(description, "html.parser").text.strip()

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

        return BookInfo(
            isbn=isbn,
            title=book_info["title"],
            description=description,
            author=author,
            publisher=next(iter(book_info.get("publishers", [])), None),
            publish_year=get_year(book_info.get("publish_date")),
            language_code=to_language_code(language) if language else None,
            number_of_pages=book_info.get("number_of_pages", None),
            first_publish_year=get_year(work_info.get("first_publish_date", None)),
            goodreads_id=goodreads_id,
        )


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
