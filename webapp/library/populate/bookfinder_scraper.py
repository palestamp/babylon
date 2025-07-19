# mypy: disable-error-code="union-attr,call-arg"

import re
import typing as t
from datetime import datetime, timezone
from urllib.parse import urlparse
import logging

import requests
from requests.adapters import HTTPAdapter, Retry
from bs4 import BeautifulSoup, NavigableString
from playwright.sync_api import sync_playwright
import time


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

        html = self._do_headless_browser_request(self.URL_PATTERN, isbn)
        if not html:
            return None
        return self._parse_book_info(isbn, html)

    def get_price_list(self, isbn, max_attempts) -> t.Optional[PriceList]:
        if not isbn:
            return None

        html = self._do_pricing_request(self.PRICING_URL, isbn, max_attempts)
        if not html:
            return None
        return self._parse_book_pricing(html)

    def _do_pricing_request(self, url, isbn, max_attempts):
        attempts = max_attempts

        while attempts > 0:
            logger.info(
                "running pricing request for isbn=%s, attempts left: %s", isbn, attempts
            )
            attempts -= 1

            text = self._do_headless_browser_request(url, isbn)
            if "we found no matching results at this time" in text:
                continue

            return text

        return None

    def _do_headless_browser_request(self, url, isbn) -> t.Optional[str]:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            print(url.format(isbn=isbn))
            page.goto(url.format(isbn=isbn), wait_until="networkidle")

            # Optionally wait longer to let WAF script run
            time.sleep(5)

            # Check if WAF token cookie is set
            cookies = context.cookies()
            token_exists = any(c["name"] == "aws-waf-token" for c in cookies)
            if not token_exists:
                logger.warning("WAF token not detected — challenge not completed")
                return None

            # Now manually reload the page
            page.reload(wait_until="networkidle")

            html = page.content()
            browser.close()

            return html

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
            language_code=(to_language_code(out.get("published"))),
        )

    def _parse_book_pricing(self, html) -> PriceList:
        out = {}

        soup = BeautifulSoup(html, "html.parser")
        spans = soup.find_all("span", class_="tooltiptext-custom")

        for span in spans:
            # Extract distributor name from the first text content
            first_content = span.contents[0]
            if hasattr(first_content, "text"):
                distributor_text = first_content.text.strip()
            else:
                distributor_text = str(first_content).strip()

            distributor = distributor_text.replace("Buy this book from ", "")

            if distributor in out:
                continue

            book_price = None
            shipping_cost = None

            # Find the table within the tooltip
            table = span.find("table")
            if not table:
                continue

            for row in only_tags(table.find_all("tr")):
                cells = only_tags(row.find_all(["th", "td"]))
                if len(cells) < 2:
                    continue

                key = cells[0].text.strip()
                value_text = cells[1].text.strip()

                # Extract price value, handling decimal points
                price_match = re.search(r"€(\d+\.?\d*)", value_text)
                if price_match:
                    value = int(float(price_match.group(1)) * 100)  # Convert to cents
                else:
                    continue

                if key == "Bookprice":
                    book_price = value
                elif key == "Shipping cost":
                    shipping_cost = value

            if book_price is not None and shipping_cost is not None:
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
