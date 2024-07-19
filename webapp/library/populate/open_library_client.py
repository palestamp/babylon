import re

import requests
from bs4 import BeautifulSoup

from .models import BookInfo, to_language_code


class OpenLibraryClient:
    def __init__(self):
        self.headers = {"User-Agent": "homeLibraryValuation palestamp@gmail.com"}

    def get_book_info(self, isbn):
        resp = requests.get(
            url=f"https://openlibrary.org/isbn/{isbn}.json",
            headers=self.headers,
        )
        if resp.status_code >= 400:
            return None

        book_info = resp.json()

        work_key = next((el["key"] for el in book_info["works"]), None)
        work_info = self.get_entity_by_key(work_key)

        author_key = next(
            (
                el["author"]["key"]
                for el in work_info["authors"]
                if el["type"]["key"] == "/type/author_role"
            ),
            None,
        )

        author_info = self.get_entity_by_key(author_key)
        language = next((el["key"] for el in book_info.get("languages", [])), None)

        description = work_info.get("description", None)
        if description:
            description = BeautifulSoup(description, "html.parser").text.strip()

        return BookInfo(
            isbn=isbn,
            title=book_info["title"],
            description=description,
            author=author_info["name"],
            publisher=next(iter(book_info["publishers"]), None),
            publish_year=get_year(book_info["publish_date"]),
            language_code=to_language_code(language) if language else None,
            number_of_pages=book_info.get("number_of_pages", None),
            first_publish_year=get_year(work_info.get("first_publish_date", None)),
            cover_id=next(iter(book_info.get("covers", [])), None),
            goodreads_id=next(
                (
                    v
                    for k, v in book_info.get("identifiers", {}).items()
                    if k == "goodreads"
                ),
                None,
            ),
        )

    def get_entity_by_key(self, key):
        return requests.get(
            url=f"https://openlibrary.org{key}.json",
            headers=self.headers,
        ).json()


def get_year(s):
    if not s:
        return None
    res = re.findall(r"[12][0-9]{3}", s)
    if res:
        return res[0]
    return None
