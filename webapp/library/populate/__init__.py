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
        bf = self.bookfinder.get_book_info(isbn)

        if ol is None:
            return bf

        return ol.merge_fields_if_none(bf)

    def get_book_price_list(self, isbn) -> t.Optional[PriceList]:
        return self.bookfinder.get_price_list(isbn)
