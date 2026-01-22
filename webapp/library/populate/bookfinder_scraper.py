# mypy: disable-error-code="union-attr,call-arg"

import typing as t
from urllib.parse import urlparse
import logging
import time
import re

from bs4 import BeautifulSoup, NavigableString
from playwright.sync_api import sync_playwright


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

    def _parse_book_info(self, isbn, html_content: str) -> BookInfo:
        soup = BeautifulSoup(html_content, 'html.parser')

        # Find the main container
        container = soup.select_one('section.w-full')
        if not container:
            return BookInfo()

        book_info = BookInfo(isbn=isbn)

        # Extract title from meta tag
        title_meta = soup.select_one('meta[itemprop="name"]')
        if title_meta:
            book_info.title = title_meta.get('content')

        # Extract author from meta tag
        author_meta = soup.select_one('meta[itemprop="author"]')
        if author_meta:
            book_info.author = author_meta.get('content')

        # Extract image link
        img = container.select_one('img[alt]')
        if img:
            book_info.image_link = img.get('src')

        # Extract publisher and year
        publisher_div = container.find('div', class_='text-sm mb-1', string=re.compile(r'Publisher:'))
        if publisher_div:
            publisher_text = publisher_div.get_text()
            # Extract publisher name (between "Publisher:" and the year)
            publisher_match = re.search(r'Publisher:\s*([^,]+)', publisher_text)
            if publisher_match:
                book_info.publisher = publisher_match.group(1).strip()

            # Extract year
            year_match = re.search(r',\s*(\d{4})', publisher_text)
            if year_match:
                book_info.publish_year = int(year_match.group(1))

        # Extract language
        language_div = container.find('div', class_='text-sm mb-4', string=re.compile(r'Language:'))
        if language_div:
            language_text = language_div.get_text()
            lang_match = re.search(r'Language:\s*(\w+)', language_text)
            if lang_match:
                book_info.language_code = lang_match.group(1).lower()

        # Extract Goodreads ID from link
        goodreads_link = container.select_one('a[href*="goodreads.com/book/show/"]')
        if goodreads_link:
            href = goodreads_link.get('href', '')
            gr_id_match = re.search(r'/book/show/(\d+)', href)
            if gr_id_match:
                book_info.goodreads_id = gr_id_match.group(1)

        # Extract description
        description_div = container.select_one('aside .text-sm.leading-relaxed')
        if description_div:
            book_info.description = description_div.get_text(strip=True)

        return book_info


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
