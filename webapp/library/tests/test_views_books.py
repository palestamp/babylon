from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from library.tests.factories import owner, read_work


class BookListPageTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        from library.models import Book

        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.owned = Book(title="Kept", author="A", purchase_date=date(2020, 1, 1))
        self.sold = Book(
            title="Gone", author="A", purchase_date=date(2020, 1, 1), sale_date=date(2021, 1, 1), sale_price=100
        )
        self.wish = Book(title="Wish", author="A")
        for book in (self.owned, self.sold, self.wish):
            book.save()

    def _get(self, **params):
        return self.client.get(reverse("library:book_list"), params, HTTP_HOST="127.0.0.1")

    def test_quick_filters_render_and_mark_the_active_one(self):
        resp = self._get(search="#own & ~#read")
        self.assertContains(resp, "filter-chip active")
        self.assertContains(resp, 'aria-current="page">unread</a>')
        self.assertNotContains(resp, 'aria-current="page">all</a>')

    def test_quick_filters_hide_list_chips_until_the_list_exists(self):
        from library.models import List
        from library.services.book_search import quick_filters

        self.assertEqual([label for label, _ in quick_filters(owner().pk)], ["all", "continue", "unread", "read"])
        List.objects.create(name="Next Reads", user=owner())
        List.objects.create(name="Sell", user=owner())
        self.assertEqual(
            [label for label, _ in quick_filters(owner().pk)],
            ["all", "continue", "next reads", "unread", "read", "to sell"],
        )

    def test_quick_filter_queries_select_the_expected_books(self):
        from library.models import List
        from library.services import lists
        from library.services.book_search import quick_filters

        lists.add_books(List.objects.create(name="Next Reads", user=owner()), [self.owned.pk, self.wish.pk])
        lists.add_books(List.objects.create(name="Sell", user=owner()), [self.owned.pk, self.sold.pk])
        titles = {
            label: sorted(b.title for b in self._get(search=query).context["page"].object_list)
            for label, query in quick_filters(owner().pk)
        }
        self.assertEqual(titles["all"], ["Gone", "Kept", "Wish"])
        self.assertEqual(titles["next reads"], ["Kept"])
        self.assertEqual(titles["unread"], ["Kept"])
        self.assertEqual(titles["read"], [])
        self.assertEqual(titles["to sell"], ["Kept"])

    def test_more_filters_are_grouped_and_use_the_current_year(self):
        from library.models import List
        from library.services.book_search import more_filters

        year = date.today().year
        groups = dict(more_filters(owner().pk))
        self.assertEqual(list(groups), ["Reading", "Library", "Clean-up"])
        self.assertIn((f"bought {year}", f"#bought:{year}"), groups["Library"])
        self.assertNotIn("gifts", [label for label, _ in groups["Library"]])
        List.objects.create(name="Gifts", user=owner())
        self.assertIn("gifts", [label for label, _ in dict(more_filters(owner().pk))["Library"]])

    def test_read_year_chips_cover_years_with_reviews_most_recent_first(self):
        from library.models import Review
        from library.services.book_search import READ_YEAR_CHIPS, more_filters

        for y in (2019, 2021, 2021, 2023, 2024, 2025):
            Review.objects.create(book=self.owned, date_read=date(y, 5, 1), user=owner())
        labels = [label for label, _ in dict(more_filters(owner().pk))["Library"] if label.startswith("read ")]
        self.assertEqual(labels, ["read 2025", "read 2024", "read 2023", "read 2021"])
        self.assertEqual(len(labels), READ_YEAR_CHIPS)
        self.assertIn(("read 2025", "#read:2025"), dict(more_filters(owner().pk))["Library"])

    def test_every_more_filter_parses_and_runs(self):
        from library.models import Book
        from library.services.book_search import more_filters

        for _, chips in more_filters(owner().pk):
            for label, query in chips:
                with self.subTest(label=label):
                    list(Book.objects.search(query, owner().pk))

    def test_more_chip_matching_the_search_is_marked_active(self):
        resp = self._get(search="#own & ~#read & #pages<250")
        self.assertEqual(resp.context["more_active"], "short unread")
        self.assertContains(resp, "short unread &#9662;")
        self.assertIsNone(self._get(search="#own & ~#read").context["more_active"])

    def test_sold_card_has_sold_class_and_wishlist_does_not(self):
        content = self._get().content.decode()
        self.assertEqual(content.count("book-sold"), 1)
        self.assertEqual(content.count("book-not-owned"), 2)

    def test_no_results_shows_empty_state_with_clear_link(self):
        resp = self._get(search="nothing-matches-this")
        self.assertContains(resp, 'id="no-results"')
        self.assertContains(resp, "Clear search")

    def test_results_have_no_empty_state(self):
        self.assertNotContains(self._get(), "no-results")


class BookListCountTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        from library.models import Book

        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        for title in ("Alpha", "Beta", "Alphabet"):
            Book(title=title, author="A", description="").save()

    def test_count_shown_on_full_page(self):
        resp = self.client.get(reverse("library:book_list"), HTTP_HOST="127.0.0.1")
        self.assertContains(resp, "3 books")
        self.assertNotContains(resp, "hx-swap-oob")

    def test_count_follows_search_via_oob(self):
        resp = self.client.get(
            reverse("library:book_list"),
            {"search": "Alpha"},
            HTTP_HOST="127.0.0.1",
            HTTP_HX_REQUEST="true",
        )
        self.assertContains(resp, "hx-swap-oob")
        self.assertContains(resp, "2 books found")


class TestReviewViews(TestCase):
    def setUp(self):
        from library.models import Book

        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.book = Book(title="Dune", author="Herbert", description="")
        self.book.save()
        self.other = Book(title="Emma", author="Austen", description="")
        self.other.save()
        self.add_url = reverse("library:review_add", args=[self.book.id])
        self.detail_url = reverse("library:book_detail", args=[self.book.id])

    def _review(self, book=None, **kwargs):
        from library.models import Review

        return Review.objects.create(book=book or self.book, date_read=date(2024, 1, 2), user=owner(), **kwargs)

    def test_add_valid_redirects_and_creates(self):
        response = self.client.post(self.add_url, {"date_read": "2024-03-04", "rating": "4", "review": "Good"})
        self.assertRedirects(response, self.detail_url, fetch_redirect_response=False)
        review = self.book.reviews.get()
        self.assertEqual((review.rating, review.review), (4, "Good"))

    def test_add_invalid_rerenders_with_errors_and_input(self):
        response = self.client.post(self.add_url, {"date_read": "not-a-date", "rating": "9", "review": "Typed"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.book.reviews.count(), 0)
        form = response.context["form"]
        self.assertIn("date_read", form.errors)
        self.assertIn("rating", form.errors)
        self.assertContains(response, "Typed", status_code=422)
        self.assertContains(response, "not-a-date", status_code=422)

    def _form(self):
        form = self.client.get(self.add_url).context["form"]
        return {"date_read": str(form["date_read"].value()), "submission": form["submission"].value()}

    def test_a_date_alone_is_a_read_and_no_review(self):
        from library.models import Book

        page = self.client.get(self.add_url)
        self.assertContains(page, "Log a read")
        self.assertContains(page, "<strong>Dune</strong> by Herbert")
        self.assertEqual(page.context["form"]["date_read"].value(), timezone.localdate())

        self.client.post(self.add_url, self._form())

        me = owner().pk
        self.assertEqual([b.title for b in Book.objects.search("#read", me)], ["Dune"])
        self.assertFalse(Book.objects.search("#reviewed", me).exists())
        self.assertContains(self.client.get(self.add_url), "Log a reread")

    def test_one_form_logs_one_read_however_often_it_is_posted(self):
        form = self._form()
        for _ in range(2):
            self.assertRedirects(self.client.post(self.add_url, form), self.detail_url, fetch_redirect_response=False)
        self.client.post(self.add_url, form | {"rating": "4"})  # gone back to and corrected
        self.assertEqual([r.rating for r in self.book.reviews.all()], [4])

        self.client.post(self.add_url, self._form())  # a reread on the same day
        self.assertEqual([r.rating for r in self.book.reviews.all()], [None, 4])

    def test_removing_a_read_recomputes_everything_from_the_rest(self):
        from library.models import Work
        from library.services.library_stats import get_yearly_reading_stats, load_finished_reads
        from library.services.reading_budget import compute_reading_budget

        self.book.number_of_pages = 100
        self.book.save()
        read_work(Work.objects.create(book=self.book, title="Part", number_of_pages=30), date(2024, 1, 2))

        def totals():
            reads = load_finished_reads(owner().pk)
            with override_settings(READING_BUDGET_START="2024-01-01"):
                budget = compute_reading_budget([], reads, today=date(2024, 6, 1))
            (year,) = get_yearly_reading_stats(reader=owner().pk)
            return budget, year, sorted(read.pages for read in reads)

        work_only = totals()
        self.assertEqual(work_only[2], [30])
        first = self._review(review="Good")
        once = totals()
        self.assertEqual(once[2], [100])
        second = self._review()

        events = self.client.get(self.detail_url).context["book_events"]
        self.assertEqual([event.review_id for event in events], [second.pk, first.pk])
        for review, before in ((second, once), (first, work_only)):
            response = self.client.post(reverse("library:review_delete", args=[self.book.id, review.pk]))
            self.assertEqual(response["HX-Redirect"], self.detail_url)
            self.assertEqual(totals(), before)
        self.assertEqual(self.client.get(self.detail_url).context["status"].is_read, False)

    def test_removing_needs_a_post(self):
        review = self._review()
        self.assertEqual(
            self.client.get(reverse("library:review_delete", args=[self.book.id, review.pk])).status_code, 405
        )

    def test_get_forms(self):
        self.assertEqual(self.client.get(self.add_url).status_code, 200)
        review = self._review(rating=3, review="Okay")
        url = reverse("library:review_edit", args=[self.book.id, review.id])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Okay")

    def test_edit_valid_updates(self):
        review = self._review(rating=3)
        url = reverse("library:review_edit", args=[self.book.id, review.id])
        response = self.client.post(url, {"date_read": "2024-05-06", "rating": "5"})
        self.assertRedirects(response, self.detail_url, fetch_redirect_response=False)
        review.refresh_from_db()
        self.assertEqual((review.date_read, review.rating), (date(2024, 5, 6), 5))

    def test_edit_invalid_keeps_review_unchanged(self):
        review = self._review(rating=3)
        url = reverse("library:review_edit", args=[self.book.id, review.id])
        response = self.client.post(url, {"date_read": "2024-05-06", "rating": "0"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("rating", response.context["form"].errors)
        review.refresh_from_db()
        self.assertEqual((review.date_read, review.rating), (date(2024, 1, 2), 3))

    def test_edit_review_of_other_book_404(self):
        review = self._review(book=self.other)
        url = reverse("library:review_edit", args=[self.book.id, review.id])
        self.assertEqual(self.client.get(url).status_code, 404)
        response = self.client.post(url, {"date_read": "2024-05-06"})
        self.assertEqual(response.status_code, 404)
        review.refresh_from_db()
        self.assertEqual(review.date_read, date(2024, 1, 2))


class TestBookListQueryBudget(TestCase):
    """The listing runs a constant number of queries and never loads image blobs."""

    def setUp(self):
        import io

        from PIL import Image

        from library.models import Book, ImageData, Review

        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        buf = io.BytesIO()
        Image.new("RGB", (4, 4), "red").save(buf, "PNG")
        for i in range(12):
            book = Book(title=f"Book {i}", author="A", isbn=str(i), purchase_date=date(2020, 1, 1))
            book.save()
            if i % 2:
                ImageData.objects.create(book=book, original_image_blob=buf.getvalue())
            if i % 3 == 0:
                Review.objects.create(book=book, rating=4, date_read=date(2021, 1, 1), user=owner())
                Review.objects.create(book=book, rating=5, date_read=date(2022, 1, 1), user=owner())

    def _queries(self, url):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response, [q["sql"] for q in ctx]

    def test_listing_loads_no_image_blobs(self):
        response, queries = self._queries(reverse("library:book_list"))
        self.assertFalse([q for q in queries if "original_image_blob" in q or "thumbnail_image_blob" in q])
        self.assertContains(response, "/thumbnail?v=")
        self.assertContains(response, "⭑⭑⭑⭑")
