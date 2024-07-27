# mypy: disable-error-code="union-attr,call-arg"

import re
import typing as t
from datetime import datetime, timezone
from urllib.parse import urlparse
import logging

import requests
from requests.adapters import HTTPAdapter, Retry
from bs4 import BeautifulSoup, NavigableString

from .proxies import ProxyRotator
from .models import PriceList, PricePoint, BookInfo, to_language_code

logger = logging.getLogger(__name__)


class BookFinderScraper:
    URL_PATTERN = "https://www.bookfinder.com/isbn/{isbn}/?st=sr&ac=qr&mode=basic&author=&title=&isbn={isbn}&lang=any&destination=nl&currency=EUR&binding=*&keywords=&publisher=&min_year=&max_year=&minprice=&maxprice="
    PRICING_URL = "https://www.bookfinder.com/isbnresults/{isbn}/?ac=qr&author=&binding=*&currency=EUR&destination=nl&isbn={isbn}&keywords=&lang=en&max_year=&maxprice=&min_year=&minprice=&mode=basic&publisher=&st=sr&title="

    def __init__(self):
        self.proxy_rotator = ProxyRotator()
        self.proxy = None
        self.session = requests.Session()
        self.session.mount(
            "https://",
            HTTPAdapter(
                max_retries=Retry(
                    total=5, backoff_factor=1, status_forcelist=[502, 503, 504]
                )
            ),
        )

    def get_book_info(self, isbn) -> t.Optional[BookInfo]:
        if not isbn:
            return None

        html = self._do_request(self.URL_PATTERN, isbn)
        if not html:
            return None
        return self._parse_book_info(isbn, html)

    def get_price_list(self, isbn) -> t.Optional[PriceList]:
        if not isbn:
            return None

        html = self._do_pricing_request(self.PRICING_URL, isbn)
        if not html:
            return None
        return self._parse_book_pricing(html)

    def _do_pricing_request(self, url, isbn):
        attempts = 5

        while attempts > 0:
            logger.info(
                "running pricing request for isbn=%s, attempts left: %s", isbn, attempts
            )
            attempts -= 1

            text = self._do_request(url, isbn)
            if "we found no matching results at this time" not in text:
                break

        return text

    def _do_request(self, url, isbn):
        res = self.session.get(
            url=url.format(isbn=isbn),
        )

        return res.text

    def _parse_goodreads_id(self, book_info) -> str | None:
        try:
            goodreads_link = book_info.find(
                "span", class_="book-rating-provider"
            ).a.get("href")
        except AttributeError:
            return None

        if isinstance(goodreads_link, list):
            goodreads_link = next(iter(goodreads_link), None)
        return str(urlparse(goodreads_link).path.split("/")[-1])

    def _parse_book_info(self, isbn, html) -> BookInfo:
        soup = BeautifulSoup(html, "html.parser")

        book_info = soup.find(id="book-info")
        title = book_info.find(class_="bf-content-header-book-title").text

        author_header = book_info.find(class_="bf-content-header-book-author")
        author = (
            " ".join(author_header.p.strong.a.text.split()) if author_header else None
        )

        description_text = None
        if description := soup.find("div", id="bookSummary"):
            description_text = description.text.strip()

        divs = book_info.find_all("div")

        out = {}
        for div in divs:
            for idx, child in enumerate(div.contents):
                if isinstance(child, NavigableString):
                    continue

                if child.name == "strong":
                    key = "".join(child.text.strip(":").lower().split())
                    value = " ".join(div.contents[idx + 1].split())
                    out[key] = value
        publisher, publish_year = parse_publisher_and_year_published(
            out.get("publisher", None)
        )

        return BookInfo(
            isbn=isbn,
            title=" ".join(title.split()),
            description=description_text,
            author=author,
            goodreads_id=self._parse_goodreads_id(book_info),
            publisher=publisher,
            publish_year=publish_year,
            language_code=(
                to_language_code(l) if (l := out.get("published")) is not None else None
            ),
        )

    def _parse_book_pricing(self, html) -> PriceList:
        out = {}

        soup = BeautifulSoup(html, "html.parser")
        spans = soup.find_all("span", class_="tooltiptext-custom")

        for span in spans:

            distributor = (
                span.contents[0].text.strip().replace("Buy this book from ", "")
            )
            if distributor in out:
                continue

            book_price = None
            shipping_cost = None

            for row in only_tags(span.table):

                th, td = only_tags(row.contents)

                key = th.text.strip()
                value = int(re.sub("[^0-9]", "", td.text))

                if key == "Bookprice":
                    book_price = value
                elif key == "Shipping cost":
                    shipping_cost = value

            if book_price and shipping_cost:
                out[distributor] = PricePoint(
                    distributor=distributor,
                    book_price=book_price,
                    shipping_cost=shipping_cost,
                )
        return PriceList(datetime.now(timezone.utc), list(out.values()))


def only_tags(contents):
    return [el for el in contents if not isinstance(el, NavigableString)]


def parse_publisher_and_year_published(s):
    if not s:
        return None, None

    parts = [el.strip() for el in s.split(",")]
    if len(parts) == 2:
        try:
            return parts[0], int(parts[1])
        except ValueError:
            return parts[0], None
    return parts[0], None
