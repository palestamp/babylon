from datetime import date

from django.test import SimpleTestCase, TestCase

from library.services import works as works_service
from library.views._helpers import positive_int

from .factories import make_book


class TestPositiveInt(SimpleTestCase):
    def test_parses_only_positive_integers(self):
        self.assertEqual(positive_int(" 12 "), 12)
        for raw in (None, "", "0", "-3", "x", "1.5"):
            self.assertIsNone(positive_int(raw), raw)


class TestWorksService(TestCase):
    def test_add_work_appends_and_stamps_read_date(self):
        book = make_book()
        first = works_service.add_work(book, title="A", number_of_pages=None, read=False)
        second = works_service.add_work(book, title="B", number_of_pages=10, read=True)
        self.assertEqual((first.position, second.position), (0, 1))
        self.assertIsNone(first.date_read)
        self.assertEqual(second.date_read, date.today())

    def test_set_date_read_toggles_read(self):
        work = works_service.add_work(make_book(), title="A", number_of_pages=None, read=False)
        works_service.set_date_read(work, date(2024, 1, 2))
        work.refresh_from_db()
        self.assertTrue(work.read)
        works_service.set_date_read(work, None)
        work.refresh_from_db()
        self.assertFalse(work.read)

    def test_import_titles_merges_and_orders(self):
        book = make_book()
        old = works_service.add_work(book, title="Old", number_of_pages=5, read=False)
        works_service.import_titles(book, [("new", None), (" OLD ", 9), ("", 3)])
        self.assertEqual([(w.title, w.number_of_pages) for w in book.works.all()], [("new", None), ("Old", 9)])
        self.assertEqual(book.works.get(pk=old.pk).position, 1)
