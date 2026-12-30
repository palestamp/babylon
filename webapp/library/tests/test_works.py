from datetime import date

from django.test import TestCase, override_settings
from django.urls import reverse

from library.tests.factories import make_review, read_date, read_work


class TestWorks(TestCase):
    def _book(self):
        from library.models import Book

        book = Book(title="Stories", author="Someone", language_code="en", description="", number_of_pages=100)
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

    def test_a_repeated_request_changes_nothing(self):
        self._login()
        book = self._book()
        work = book.works.create(title="A", number_of_pages=20)
        url = reverse("library:work_set_read", args=[work.pk])

        for body in ("read=false&read=true", "read=true"):
            response = self.client.patch(url, body)
            self.assertEqual(read_date(work), (True, date.today()))
        self.assertContains(response, "20 / 100 pages read (20%)")
        self.assertContains(response, ">started<")

        self.client.patch(reverse("library:work_update_date_read", args=[work.pk]), "date_read=2024-03-05")
        self.client.patch(url, "read=true")
        self.assertEqual(read_date(work), (True, date(2024, 3, 5)))

        for _ in range(2):
            self.assertContains(self.client.patch(url, "read=false"), ">unread<")
            self.assertEqual(read_date(work), (False, None))
        for body in ("", "read=maybe"):
            self.assertEqual(self.client.patch(url, body).status_code, 400)

    def test_finishing_the_book_is_offered_with_the_last_works_date(self):
        self._login()
        book = self._book()
        works = [book.works.create(title=title) for title in "AB"]
        read_work(works[0], date(2024, 5, 1))
        url = reverse("library:work_set_read", args=[works[1].pk])
        self.assertNotContains(self.client.get(reverse("library:book_detail", args=[book.pk])), "Finish the book")

        self.assertContains(self.client.patch(url, "read=true"), "Finish the book")
        offer = f"{reverse('library:review_add', args=[book.pk])}?date_read=2024-05-01"
        response = self.client.patch(
            reverse("library:work_update_date_read", args=[works[1].pk]), "date_read=2024-04-01"
        )
        self.assertContains(response, offer)
        self.assertFalse(book.reviews.exists())  # only offered

        form = self.client.get(offer).context["form"]
        self.assertEqual(form["date_read"].value(), date(2024, 5, 1))
        make_review(book, date(2024, 5, 1))
        self.assertNotContains(self.client.get(reverse("library:book_detail", args=[book.pk])), "Finish the book")

    def test_someone_who_only_keeps_reading_ticks_works_and_a_visitor_only_sees_them(self):
        from django.contrib.auth.models import Permission, User

        book = self._book()
        work = book.works.create(title="Part")
        detail = reverse("library:book_detail", args=[book.pk])
        for name, codenames, ticks in (
            ("reader", ["open_library", "keep_reading"], True),
            ("v", ["open_library"], False),
        ):
            with self.subTest(name):
                user = User.objects.create_user(name, password="p")
                user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
                self.client.force_login(user)
                page = self.client.get(detail)
                self.assertContains(page, "Part")
                self.assertEqual('type="checkbox"' in page.content.decode(), ticks)
                self.assertNotContains(page, "edit the works")
                response = self.client.patch(reverse("library:work_set_read", args=[work.pk]), "read=true")
                self.assertEqual(response.status_code, 200 if ticks else 403)

    def test_the_editor_offers_lookups_only_with_a_key(self):
        self._login()
        url = reverse("library:works_manage", args=[self._book().pk])
        for key, offered in (("", False), ("k", True)):
            with self.subTest(key=key), override_settings(OPENAI_API_KEY=key):
                page = self.client.get(url).content.decode()
                self.assertEqual("Find works" in page, offered)
                self.assertEqual("Upload photos" in page, offered)
                self.assertEqual("needs an OpenAI key" in page, not offered)
                self.assertIn("Add Work", page)

    def _login(self):
        from django.contrib.auth.models import User

        User.objects.create_superuser("u", password="p")
        self.client.login(username="u", password="p")

    @override_settings(OPENAI_API_KEY="k")
    def test_scan_works_returns_candidates(self):
        from unittest import mock

        from library.services.works_researcher import (
            FoundWork,
            WorksResult,
            scan_works,
        )

        output = WorksResult(works=[FoundWork(title="A", start_page=1), FoundWork(title="B", start_page=31)])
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

        with mock.patch("library.services.works_researcher.Runner.run_sync", side_effect=RuntimeError):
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
        with mock.patch("library.views.works.scan_works") as scan:
            response = self.client.post(url)
            self.assertContains(response, "Choose between 1 and")
            response = self.client.post(url, {"photos": SimpleUploadedFile("a.txt", b"x", "text/plain")})
            self.assertContains(response, "Only images")
            scan.assert_not_called()

    def test_works_import_updates_pages_of_existing_work(self):

        self._login()
        book = self._book()
        old = read_work(book.works.create(title="Old", number_of_pages=5), date(2024, 1, 2))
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
        self.assertEqual(read_date(old), (True, date(2024, 1, 2)))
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
        self.assertEqual([w.title for w in book.works.all()], ["First", "Second", "Third", "Extra"])

    def test_update_date_read(self):

        from django.contrib.auth.models import User

        User.objects.create_superuser("u", password="p")
        self.client.login(username="u", password="p")
        work = self._book().works.create(title="A")
        url = f"/library/works/{work.pk}/date-read"

        self.client.patch(url, "date_read=2024-03-05")
        self.assertEqual(read_date(work), (True, date(2024, 3, 5)))

        self.assertEqual(self.client.patch(url, "date_read=nope").status_code, 400)

        self.client.patch(url, "date_read=")
        self.assertEqual(read_date(work), (True, None))

    def test_book_page_shows_works_pages_percent(self):
        from django.contrib.auth.models import User

        User.objects.create_superuser("u", password="p")
        self.client.login(username="u", password="p")
        book = self._book()  # 100 pages
        read_work(book.works.create(title="A", number_of_pages=25))
        book.works.create(title="B", number_of_pages=50)

        response = self.client.get(reverse("library:book_detail", args=(book.pk,)))
        self.assertContains(response, "25 / 100 pages read (25%)")

    def test_book_page_says_when_the_works_are_longer_than_the_book(self):
        from django.contrib.auth.models import User

        User.objects.create_superuser("u", password="p")
        self.client.login(username="u", password="p")
        book = self._book()  # 100 pages
        read_work(book.works.create(title="A", number_of_pages=64))
        wrong = read_work(book.works.create(title="B", number_of_pages=72))
        url = reverse("library:book_detail", args=(book.pk,))

        response = self.client.get(url)
        self.assertContains(response, "The works add up to 136 pages, but the book has 100")
        self.assertContains(response, "136 pages read")
        self.assertNotContains(response, "%)</small>")

        wrong.number_of_pages = 27
        wrong.save()
        response = self.client.get(url)
        self.assertContains(response, "91 / 100 pages read (91%)")
        self.assertNotContains(response, "add up to")

    def test_book_page_hides_works_pages_without_page_counts(self):
        from django.contrib.auth.models import User

        User.objects.create_superuser("u", password="p")
        self.client.login(username="u", password="p")
        book = self._book()
        read_work(book.works.create(title="A"))

        response = self.client.get(reverse("library:book_detail", args=(book.pk,)))
        self.assertNotContains(response, "pages read (")
