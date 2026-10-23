from datetime import date

from django.db.models import Max

from library.models import Book, Work


def add_work(book: Book, *, title: str, number_of_pages: int | None, read: bool) -> Work:
    """Append a work to the end of the book's table of contents."""
    last_position = book.works.aggregate(last=Max("position"))["last"]
    return Work.objects.create(
        book=book,
        title=title,
        read=read,
        number_of_pages=number_of_pages,
        date_read=date.today() if read else None,
        position=0 if last_position is None else last_position + 1,
    )
