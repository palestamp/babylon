import re
import typing as t
from datetime import datetime, timezone
from urllib.parse import urlparse


import requests
from bs4 import BeautifulSoup, NavigableString

from .proxies import ProxyRotator
from .models import PriceList, PricePoint, BookInfo, to_language_code


class BookFinderScraper:
    URL_PATTERN = "http://www.bookfinder.com/isbn/{isbn}/?st=sr&ac=qr&mode=basic&author=&title=&isbn={isbn}&lang=any&destination=nl&currency=EUR&binding=*&keywords=&publisher=&min_year=&max_year=&minprice=&maxprice="
    PRICING_URL = "http://www.bookfinder.com/isbnresults/{isbn}/?ac=qr&author=&binding=*&currency=EUR&destination=nl&isbn={isbn}&keywords=&lang=en&max_year=&maxprice=&min_year=&minprice=&mode=basic&publisher=&st=sr&title="

    def __init__(self):
        self.proxy_rotator = ProxyRotator()
        self.proxy = None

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

        html = self._do_request(self.PRICING_URL, isbn)
        if not html:
            print("get_price_list no response")
            return None
        return self._parse_book_pricing(html)

    def _do_request(self, url, isbn):
        attempts = 10
        while attempts > 0:
            attempts -= 1
            print(url.format(isbn=isbn))
            res = requests.get(
                url=url.format(isbn=isbn),
                # proxies=self.proxy,
            )

            if res.status_code >= 400:
                self.proxy_rotator.invalidate()
                self.proxy = {"http": self.proxy_rotator.get_working()}
                continue

            print(res.text)

            return res.text

        return None

    def _parse_book_info(self, isbn, html) -> BookInfo:
        print(html)

        soup = BeautifulSoup(html, "html.parser")

        book_info = soup.find(id="book-info")
        title = book_info.find(class_="bf-content-header-book-title").text

        author = book_info.find(class_="bf-content-header-book-author").p.strong.a.text
        goodreads_link = book_info.find("span", class_="book-rating-provider").a.get(
            "href"
        )

        description = soup.find("div", id="bookSummary")
        if description:
            description = description.text.strip()
            print("-" * 30)
            print(description)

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
        print(out)
        print(publisher, publish_year)
        return BookInfo(
            isbn=isbn,
            title=" ".join(title.split()),
            description=description,
            author=" ".join(author.split()),
            goodreads_id=urlparse(goodreads_link).path.split("/")[-1],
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

            out[distributor] = PricePoint(
                distributor=distributor,
                book_price=book_price,
                shipping_cost=shipping_cost,
            )
            print(out[distributor])
        return PriceList(datetime.now(timezone.utc), out.values())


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


if __name__ == "__main__":
    bf_client = BookFinderScraper()

    with open("populate/bookfinder.html") as source:
        html = source.read()

        print(bf_client._parse_book_info("asd", html))
