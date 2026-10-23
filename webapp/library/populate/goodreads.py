import datetime
import json
import logging
import typing as t

import requests
from bs4 import BeautifulSoup

from .. import http_client
from .models import BookInfo, ParseError, to_language_code

logger = logging.getLogger(__name__)

JSON = dict[str, t.Any]


def _dig(obj: t.Any, *path: str) -> t.Any:
    """Follow `path` through nested dicts; None as soon as a step is missing."""
    for key in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


class GoodreadsClient:
    book_page = "https://www.goodreads.com/book/show/{goodreads_id}"

    def get_book_info(self, goodreads_id: str | int | None) -> t.Optional[BookInfo]:
        if not goodreads_id:
            return None

        html = self._do_request(self.book_page.format(goodreads_id=goodreads_id))
        if not html:
            return None
        try:
            return self._parse_book_info(str(goodreads_id), html)
        except ParseError as e:
            logger.warning("Goodreads book %s: unexpected page: %s", goodreads_id, e)
            return None

    def _parse_book_info(self, goodreads_id: str, html: str) -> BookInfo:
        soup = BeautifulSoup(html, "html.parser")
        script = soup.find("script", id="__NEXT_DATA__")
        if script is None:
            raise ParseError("no __NEXT_DATA__ script (layout change or bot wall?)")
        try:
            obj = json.loads(script.text)
        except ValueError as e:
            raise ParseError(f"__NEXT_DATA__ is not valid JSON: {e}") from e
        return self._load_from_obj(goodreads_id, obj)

    def _load_from_obj(self, goodreads_id: str, obj: JSON) -> BookInfo:
        apollo_state = _dig(obj, "props", "pageProps", "apolloState")
        if not isinstance(apollo_state, dict):
            raise ParseError("no apolloState in page data")

        for key, value in apollo_state.items():
            if not (
                key.startswith("Book:")
                and isinstance(value, dict)
                and str(value.get("legacyId")) == str(goodreads_id)
            ):
                continue

            details = value.get("details")
            contributor_ref = _dig(value, "primaryContributorEdge", "node", "__ref")
            work_ref = _dig(value, "work", "__ref")
            work_details = _dig(apollo_state, work_ref, "details") if work_ref else None
            publication_date = _dig(details, "publicationTime")
            first_publication_date = _dig(work_details, "publicationTime")

            return BookInfo(
                isbn=_dig(details, "isbn13"),
                title=value.get("title"),
                description=value.get("description"),
                author=(
                    _dig(apollo_state, contributor_ref, "name")
                    if contributor_ref
                    else None
                ),
                goodreads_id=goodreads_id,
                publisher=_dig(details, "publisher"),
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
                language_code=to_language_code(_dig(details, "language", "name")),
                number_of_pages=_dig(details, "numPages"),
                image_link=value.get("imageUrl"),
            )

        raise ParseError(f"no Book entry with legacyId {goodreads_id}")

    def _timestamp_to_year(self, timestamp: float) -> int:
        try:
            # TODO: handle BC dates correclty
            return datetime.datetime.fromtimestamp(timestamp / 1000).year
        except (ValueError, OverflowError, OSError, TypeError):
            return 0

    def _do_request(self, url: str) -> str | None:
        try:
            return http_client.get(url).text
        except requests.RequestException as e:
            logger.warning("Goodreads request failed for %s: %s", url, e)
            return None
