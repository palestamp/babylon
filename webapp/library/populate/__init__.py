import typing as t

from .open_library_client import OpenLibraryClient
from .goodreads import GoodreadsClient
from .models import BookInfo
from ..services.notifications import NotificationWriter


class BookInfoProvider:
    def __init__(self, notifier: NotificationWriter) -> None:
        self.openlibrary = OpenLibraryClient()
        self.goodreads = GoodreadsClient()
        self.notifier = notifier

    def get_book_info(
        self, isbn: t.Optional[str], goodreads_id: str | int | None = None
    ) -> t.Optional[BookInfo]:
        infos: list[t.Optional[BookInfo]] = []

        if isbn:
            self.notifier.write("Searching Open Library...")
            infos.append(self.openlibrary.get_book_info(isbn))

        candidate_ids: list[str | int | None] = [goodreads_id]
        candidate_ids.extend(e.goodreads_id for e in infos if e)
        found_id = next((i for i in candidate_ids if i), None)
        if found_id:
            self.notifier.write("Looking up goodreads...")
            infos.insert(0, self.goodreads.get_book_info(found_id))

        out: t.Optional[BookInfo] = None
        for bi in filter(None, infos):
            if not out:
                out = bi
            else:
                out = out.merge_fields_if_none(bi)

        return out
