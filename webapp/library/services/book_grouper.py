import enum
import itertools

from ..models import Book


class BookGrouper:
    class T(enum.Enum):
        author = "author"
        work_decade = "work_decade"
        edition_year = "edition_year"
        price_bucket = "price_bucket"
        by_title = "title"

    def by(self, grouping):
        if grouping == self.T.author:
            groups = self.by_author()
        elif grouping == self.T.work_decade:
            groups = self.by_work_decade()
        else:
            groups = self.by_title()

        # Preparing for Django template
        # see https://stackoverflow.com/questions/6906593/itertools-groupby-in-a-django-template
        return [(k, list(v)) for k, v in groups]

    def by_author(self):
        def get_author(book):
            return book.author

        books = Book.objects.all().order_by("author")
        return itertools.groupby(books, key=get_author)

    def by_title(self):
        books = Book.objects.defer("description").all().order_by("title")
        return itertools.groupby(books, key=lambda book: (book.title or "-")[0])

    def by_work_decade(self):
        def get_decade(book: Book | None):
            if not book or not book.first_publish_year:
                return None

            return book.first_publish_year // 10 * 10

        books = Book.objects.all().order_by("-first_publish_year")
        return itertools.groupby(books, key=get_decade)
