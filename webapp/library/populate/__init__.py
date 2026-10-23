from ..services.notifications import NotificationWriter
from .goodreads import GoodreadsClient
from .models import BookInfo
from .open_library_client import OpenLibraryClient


class BookInfoProvider:
    def __init__(self, notifier: NotificationWriter) -> None:
        self.openlibrary = OpenLibraryClient()
        self.goodreads = GoodreadsClient()
        self.notifier = notifier

    def get_book_info(self, isbn: str | None, goodreads_id: str | int | None = None) -> BookInfo | None:
        infos: list[BookInfo | None] = []

        if isbn:
            self.notifier.write("Searching Open Library...")
            infos.append(self.openlibrary.get_book_info(isbn))

        candidate_ids: list[str | int | None] = [goodreads_id]
        candidate_ids.extend(e.goodreads_id for e in infos if e)
        found_id = next((i for i in candidate_ids if i), None)
        if found_id:
            self.notifier.write("Looking up goodreads...")
            infos.insert(0, self.goodreads.get_book_info(found_id))

        out: BookInfo | None = None
        for bi in filter(None, infos):
            out = bi if not out else out.merge_fields_if_none(bi)

        return out
