import typing as t
import json
import datetime

import requests
from bs4 import BeautifulSoup

from .models import BookInfo, to_language_code


class GoodreadsClient:
    book_page = "https://www.goodreads.com/book/show/{goodreads_id}"

    def __init__(self):
        self.session = requests.Session()

    def get_book_info(self, goodreads_id) -> t.Optional[BookInfo]:
        if not goodreads_id:
            return None

        html = self._do_request(self.book_page.format(goodreads_id=goodreads_id))
        if not html:
            return None
        return self._parse_book_info(goodreads_id, html)

    def _parse_book_info(self, goodreads_id, html):
        soup = BeautifulSoup(html, "html.parser")
        text = soup.find("script", id="__NEXT_DATA__").text
        return self._load_from_obj(goodreads_id, json.loads(text))

    def _load_from_obj(self, goodreads_id, obj):
        apollo_state = obj["props"]["pageProps"]["apolloState"]

        for key, value in apollo_state.items():
            if key.startswith("Book:") and str(value["legacyId"]) == str(goodreads_id):
                primary_contributor_ref = value["primaryContributorEdge"]["node"][
                    "__ref"
                ]
                work_ref = value["work"]["__ref"]

                title = value["title"]
                description = value["description"]
                author_name = apollo_state[primary_contributor_ref]["name"]
                image_link = value["imageUrl"]
                num_of_pages = value["details"]["numPages"]
                publisher = value["details"]["publisher"]
                isbn = value["details"]["isbn13"]
                language = value["details"]["language"]["name"]
                publication_date = value["details"]["publicationTime"]
                first_publication_date = apollo_state[work_ref]["details"][
                    "publicationTime"
                ]

                return BookInfo(
                    isbn=isbn,
                    title=title,
                    description=description,
                    author=author_name,
                    goodreads_id=goodreads_id,
                    publisher=publisher,
                    publish_year=(
                        self._timestamp_to_year(publication_date)
                        if publication_date
                        else None
                    ),
                    first_publish_year=(
                        self._timestamp_to_year(first_publication_date)
                        if first_publication_date
                        else None
                    ),
                    language_code=to_language_code(language),
                    number_of_pages=num_of_pages,
                    image_link=image_link,
                )

    def _timestamp_to_year(self, timestamp):
        try:
            # TODO: handle BC dates correclty
            return datetime.datetime.fromtimestamp(timestamp / 1000).year
        except ValueError:
            return 0

    def _do_request(self, url):
        return self.session.get(url).text
