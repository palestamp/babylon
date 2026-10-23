import unittest
from datetime import date
from django.test import TestCase, override_settings
from django.urls import reverse


class TestWorks(TestCase):
    def _book(self):
        from library.models import Book

        book = Book(title="Stories", author="Someone", language_code="en", description="",
                    number_of_pages=100)
        book.save()
        return book

    def test_derive_page_counts(self):
        from library.services.works_researcher import FoundWork, derive_page_counts

        found = [
            FoundWork(title="A", start_page=1),
            FoundWork(title="B", start_page=31),
            FoundWork(title="C", start_page=61),
        ]
        counts = [c.number_of_pages for c in derive_page_counts(found, 100)]
        self.assertEqual(counts, [30, 30, 40])

    def test_derive_page_counts_invalid(self):
        from library.services.works_researcher import FoundWork, derive_page_counts

        found = [
            FoundWork(title="A", start_page=50),
            FoundWork(title="B", start_page=10),  # not increasing
            FoundWork(title="C", start_page=None),
        ]
        counts = [c.number_of_pages for c in derive_page_counts(found, 100)]
        self.assertEqual(counts, [None, None, None])

    def test_toggle_read_sets_and_clears_date(self):
        from datetime import date

        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        work = self._book().works.create(title="A")

        self.client.patch(f"/library/works/{work.pk}/toggle-read")
        work.refresh_from_db()
        self.assertTrue(work.read)
        self.assertEqual(work.date_read, date.today())

        self.client.patch(f"/library/works/{work.pk}/toggle-read")
        work.refresh_from_db()
        self.assertFalse(work.read)
        self.assertIsNone(work.date_read)

    def _login(self):
        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")

    @override_settings(OPENAI_API_KEY="k")
    def test_scan_works_returns_candidates(self):
        from unittest import mock

        from library.services.works_researcher import (
            FoundWork,
            WorksResult,
            scan_works,
        )

        output = WorksResult(
            works=[FoundWork(title="A", start_page=1), FoundWork(title="B", start_page=31)]
        )
        with mock.patch(
            "library.services.works_researcher.Runner.run_sync",
            return_value=mock.Mock(final_output=output),
        ):
            candidates, error = scan_works(self._book(), [(b"x", "image/png")])
        self.assertIsNone(error)
        self.assertEqual([c.number_of_pages for c in candidates], [30, 70])

    @override_settings(OPENAI_API_KEY="k")
    def test_scan_works_failure_returns_error(self):
        from unittest import mock

        from library.services.works_researcher import scan_works

        with mock.patch(
            "library.services.works_researcher.Runner.run_sync", side_effect=RuntimeError
        ):
            candidates, error = scan_works(self._book(), [(b"x", "image/png")])
        self.assertEqual(candidates, [])
        self.assertTrue(error)

    @override_settings(OPENAI_API_KEY="")
    def test_works_need_an_api_key(self):
        from library.services.works_researcher import find_works, scan_works

        candidates, error = scan_works(self._book(), [(b"x", "image/png")])
        self.assertEqual((candidates, error), ([], "Reading the photos needs OPENAI_API_KEY."))
        candidates, error = find_works(self._book())
        self.assertEqual((candidates, error), ([], "Works lookup needs OPENAI_API_KEY."))

    def test_works_scan_view_validates_photos(self):
        from unittest import mock

        from django.core.files.uploadedfile import SimpleUploadedFile

        self._login()
        url = f"/library/books/{self._book().pk}/works/scan"
        with mock.patch("library.views.scan_works") as scan:
            response = self.client.post(url)
            self.assertContains(response, "Choose between 1 and")
            response = self.client.post(
                url, {"photos": SimpleUploadedFile("a.txt", b"x", "text/plain")}
            )
            self.assertContains(response, "Only images")
            scan.assert_not_called()

    def test_works_import_updates_pages_of_existing_work(self):
        from datetime import date

        self._login()
        book = self._book()
        old = book.works.create(
            title="Old", read=True, date_read=date(2024, 1, 2), number_of_pages=5
        )
        response = self.client.post(
            f"/library/books/{book.pk}/works/import",
            {
                "selected": ["0", "1"],
                "title": ["old", "New"],
                "pages": ["15", ""],
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        old.refresh_from_db()
        self.assertEqual(old.number_of_pages, 15)
        self.assertTrue(old.read)
        self.assertEqual(old.date_read, date(2024, 1, 2))
        self.assertIsNone(book.works.get(title="New").number_of_pages)

    def test_works_import_orders_by_contents(self):
        self._login()
        book = self._book()
        book.works.create(title="Second")
        book.works.create(title="Extra")
        self.client.post(
            f"/library/books/{book.pk}/works/import",
            {
                "selected": ["0", "1", "2"],
                "title": ["First", "Second", "Third"],
                "pages": ["", "", ""],
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(
            [w.title for w in book.works.all()], ["First", "Second", "Third", "Extra"]
        )

    def test_update_date_read(self):
        from datetime import date

        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        work = self._book().works.create(title="A")
        url = f"/library/works/{work.pk}/date-read"

        self.client.patch(url, "date_read=2024-03-05")
        work.refresh_from_db()
        self.assertTrue(work.read)
        self.assertEqual(work.date_read, date(2024, 3, 5))

        self.assertEqual(self.client.patch(url, "date_read=nope").status_code, 400)

        self.client.patch(url, "date_read=")
        work.refresh_from_db()
        self.assertFalse(work.read)
        self.assertIsNone(work.date_read)

    def test_book_page_shows_works_pages_percent(self):
        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        book = self._book()  # 100 pages
        book.works.create(title="A", read=True, number_of_pages=25)
        book.works.create(title="B", read=False, number_of_pages=50)

        response = self.client.get(reverse("library:book_detail", args=(book.pk,)))
        self.assertContains(response, "25 / 100 pages read (25%)")

    def test_book_page_hides_works_pages_without_page_counts(self):
        from django.contrib.auth.models import User

        User.objects.create_user("u", password="p")
        self.client.login(username="u", password="p")
        book = self._book()
        book.works.create(title="A", read=True)

        response = self.client.get(reverse("library:book_detail", args=(book.pk,)))
        self.assertNotContains(response, "pages read (")
