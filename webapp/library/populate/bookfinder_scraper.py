# mypy: disable-error-code="union-attr,call-arg"

import typing as t
from urllib.parse import urlparse
import logging

from bs4 import BeautifulSoup, NavigableString
from playwright.sync_api import sync_playwright
import time


from .models import BookInfo, to_language_code


logger = logging.getLogger(__name__)


class BookFinderScraper:
    URL_PATTERN = "https://www.bookfinder.com/isbn/{isbn}/?st=sr&ac=qr&mode=basic&author=&title=&isbn={isbn}&lang=any&destination=nl&currency=EUR&binding=*&keywords=&publisher=&min_year=&max_year=&minprice=&maxprice="

    def get_book_info(self, isbn) -> t.Optional[BookInfo]:
        if not isbn:
            return None

        html = self._do_headless_browser_request(self.URL_PATTERN, isbn)
        if not html:
            return None
        return self._parse_book_info(isbn, html)

    def _do_headless_browser_request(self, url, isbn) -> t.Optional[str]:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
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
