from datetime import date

from django.test import SimpleTestCase, TestCase

from library.models import WorkRead
from library.services import works as works_service
from library.views._helpers import positive_int

from .factories import make_book, owner, read_date


class TestPositiveInt(SimpleTestCase):
    def test_parses_only_positive_integers(self):
        self.assertEqual(positive_int(" 12 "), 12)
        for raw in (None, "", "0", "-3", "x", "1.5"):
            self.assertIsNone(positive_int(raw), raw)


class TestWorksService(TestCase):
    def test_add_work_appends_and_stamps_read_date(self):
        book = make_book()
        first = works_service.add_work(book, title="A", number_of_pages=None, read=False, reader=owner().pk)
        second = works_service.add_work(book, title="B", number_of_pages=10, read=True, reader=owner().pk)
        self.assertEqual((first.position, second.position), (0, 1))
        self.assertEqual(read_date(first), (False, None))
        self.assertEqual(read_date(second), (True, date.today()))

    def test_add_work_records_no_read_without_a_reader(self):
        work = works_service.add_work(make_book(), title="A", number_of_pages=None, read=True, reader=None)
        self.assertFalse(WorkRead.objects.filter(work=work).exists())

    def test_a_date_marks_it_read_and_clearing_it_keeps_the_read(self):
        work = works_service.add_work(make_book(), title="A", number_of_pages=None, read=False, reader=owner().pk)
        works_service.set_date_read(work, owner().pk, date(2024, 1, 2))
        self.assertEqual(read_date(work), (True, date(2024, 1, 2)))
        works_service.set_date_read(work, owner().pk, None)
        self.assertEqual(read_date(work), (True, None))

    def test_import_titles_merges_and_orders(self):
        book = make_book()
        old = works_service.add_work(book, title="Old", number_of_pages=5, read=False, reader=owner().pk)
        works_service.import_titles(book, [("new", None), (" OLD ", 9), ("", 3)])
        self.assertEqual([(w.title, w.number_of_pages) for w in book.works.all()], [("new", None), ("Old", 9)])
        self.assertEqual(book.works.get(pk=old.pk).position, 1)
