ISBNS = """9785862183405
9780007378340
9780141180892
9780982046487
9780226924496
9780571339792""".strip().split()
import typing as t

from .bookfinder_scraper import BookFinderScraper
from .open_library_client import OpenLibraryClient
from .models import BookInfo, PriceList


class BookInfoProvider:
    def __init__(self) -> None:
        self.bookfinder = BookFinderScraper()
        self.openlibrary = OpenLibraryClient()

    def get_book_info(self, isbn) -> t.Optional[BookInfo]:
        ol = self.openlibrary.get_book_info(isbn)
        if ol is None:
            return self.bookfinder.get_book_info(isbn)

        if (
            ol.goodreads_id is not None
            and ol.language_code is not None
            and ol.description is not None
        ):
            return ol

        bf = self.bookfinder.get_book_info(isbn)
        ol.goodreads_id = bf.goodreads_id
        ol.language_code = bf.language_code
        return ol

    def get_book_price_list(self, isbn) -> t.Optional[PriceList]:
        return self.bookfinder.get_price_list(isbn)
