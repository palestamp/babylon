import typing as t

from .bookfinder_scraper import BookFinderScraper
from .open_library_client import OpenLibraryClient
from .goodreads import GoodreadsClient
from .models import BookInfo
from ..services.notifications import NotificationWriter


class BookInfoProvider:
    def __init__(self, notifier: NotificationWriter) -> None:
        self.bookfinder = BookFinderScraper()
        self.openlibrary = OpenLibraryClient()
        self.goodreads = GoodreadsClient()
        self.notifier = notifier

    def get_book_info(self, isbn, goodreads_id=None) -> t.Optional[BookInfo]:
        infos = []

        if isbn:
            self.notifier.write("Searching Open Library...")
            infos.append(self.openlibrary.get_book_info(isbn))
            self.notifier.write("Searching BookFinder...")
            infos.append(self.bookfinder.get_book_info(isbn))

        goodreads_id = next(
            filter(None, [goodreads_id] + [e.goodreads_id for e in infos if e]), None
        )
        if goodreads_id:
            self.notifier.write("Looking up goodreads...")
            infos.insert(0, self.goodreads.get_book_info(goodreads_id))

        out: t.Optional[BookInfo] = None
        for bi in filter(None, infos):
            if not out:
                out = bi
            else:
                out = out.merge_fields_if_none(bi)

        return out
