from datetime import date
from django.contrib.auth import get_user_model
from django.http import HttpResponseRedirect
from django.test import Client
from django.test import TestCase
from django.urls import reverse


class TestListViews(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from library.models import Book

        self.client.force_login(get_user_model().objects.create_user("u", password="p"))
        self.books = []
        for i in range(3):
            book = Book(title=f"Book {i}", author="Author", description="")
            book.save(image_link_changed=False, generate_embedding=False)
            self.books.append(book)
        self.ids = [b.id for b in self.books]

    def _order(self, list_):
        return [a.book_id for a in list_.ordered_assignments()]

    def test_login_required(self):
        from django.test import Client
        from django.urls import reverse

        response = Client().get(reverse("library:list_index"))
        self.assertEqual(response.status_code, 302)
        assert isinstance(response, HttpResponseRedirect)
        self.assertIn("login", response.url)

    def test_index_lists_names_and_counts(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("Sci-fi")
        lists.add_books(list_, self.ids[:2])
        response = self.client.get(reverse("library:list_index"))
        self.assertContains(response, "Sci-fi")
        self.assertContains(response, "2 books")

    def test_index_shows_book_covers_per_list(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("Sci-fi")
        lists.add_books(list_, self.ids)
        response = self.client.get(reverse("library:list_index"))
        covers = response.context["lists"][0].covers
        self.assertEqual(len(covers), min(len(self.ids), lists.COVERS_PER_LIST))
        self.assertContains(response, "list-card-covers")

    def test_index_orders_lists_by_book_count_descending(self):
        from django.urls import reverse
        from library.services import lists

        small, big, empty = lists.create_list("A small"), lists.create_list("B big"), lists.create_list("C empty")
        lists.add_books(small, self.ids[:1])
        lists.add_books(big, self.ids[:2])
        response = self.client.get(reverse("library:list_index"))
        self.assertEqual([x.pk for x in response.context["lists"]], [big.pk, small.pk, empty.pk])

    def test_create_list_redirects_to_detail(self):
        from django.urls import reverse
        from library.models import List

        response = self.client.post(reverse("library:list_create"), {"name": "  Reading  "})
        list_ = List.objects.get()
        self.assertEqual(list_.name, "Reading")
        self.assertRedirects(response, reverse("library:list_detail", args=(list_.pk,)))

    def test_create_list_rejects_blank_name(self):
        from django.urls import reverse
        from library.models import List

        response = self.client.post(reverse("library:list_create"), {"name": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(List.objects.exists())

    def test_detail_shows_books_in_order(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, list(reversed(self.ids)))
        response = self.client.get(reverse("library:list_detail", args=(list_.pk,)))
        content = response.content.decode()
        self.assertLess(content.index("Book 2"), content.index("Book 0"))

    def test_rename(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("Old")
        self.client.post(reverse("library:list_rename", args=(list_.pk,)), {"name": "New"})
        list_.refresh_from_db()
        self.assertEqual(list_.name, "New")

    def test_delete_list_keeps_books(self):
        from django.urls import reverse
        from library.models import Book, List
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        response = self.client.post(
            reverse("library:list_delete", args=(list_.pk,)), HTTP_HX_REQUEST="true"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Redirect"], reverse("library:list_index"))
        self.assertFalse(List.objects.exists())
        self.assertEqual(Book.objects.count(), 3)

    def test_index_has_delete_button_per_list(self):
        from django.urls import reverse
        from library.services import lists

        a, b = lists.create_list("A"), lists.create_list("B")
        response = self.client.get(reverse("library:list_index"))
        for list_ in (a, b):
            self.assertContains(response, f'hx-post="{reverse("library:list_delete", args=(list_.pk,))}"')

    def test_add_books_to_existing_list_from_detail_page(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        response = self.client.post(
            reverse("library:list_add_books", args=(list_.pk,)),
            {"book_ids": [self.ids[1], self.ids[0], 9999, "junk"]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self._order(list_), [self.ids[1], self.ids[0]])

    def test_add_books_creates_new_list(self):
        from django.urls import reverse
        from library.models import List

        response = self.client.post(
            reverse("library:list_add_books"),
            {"book_ids": self.ids, "new_list_name": "Fresh"},
        )
        self.assertContains(response, "Added 3 books")
        self.assertEqual(self._order(List.objects.get(name="Fresh")), self.ids)

    def test_add_books_to_existing_list_by_post_param(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:1])
        response = self.client.post(
            reverse("library:list_add_books"),
            {"book_ids": self.ids, "list_id": list_.pk},
        )
        self.assertContains(response, "Added 2 books")

    def test_add_books_without_list_or_name_is_rejected(self):
        from django.urls import reverse
        from library.models import List

        response = self.client.post(reverse("library:list_add_books"), {"book_ids": self.ids})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(List.objects.exists())

    def test_remove_book(self):
        from django.urls import reverse
        from library.models import Book
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        self.client.post(reverse("library:list_remove_book", args=(list_.pk, self.ids[1])))
        self.assertEqual(self._order(list_), [self.ids[0], self.ids[2]])
        self.assertTrue(Book.objects.filter(pk=self.ids[1]).exists())

    def test_move_book(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        url = reverse("library:list_move_book", args=(list_.pk, self.ids[2]))
        response = self.client.post(url, {"before": self.ids[0]})
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self._order(list_), [self.ids[2], self.ids[0], self.ids[1]])

    def test_move_book_bad_requests(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:2])
        url = reverse("library:list_move_book", args=(list_.pk, self.ids[0]))
        self.assertEqual(self.client.post(url, {}).status_code, 400)
        self.assertEqual(self.client.post(url, {"after": "abc"}).status_code, 400)
        # neighbour not in this list
        self.assertEqual(self.client.post(url, {"after": self.ids[2]}).status_code, 400)

    def test_book_search_excludes_books_already_in_list(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:1])
        response = self.client.get(
            reverse("library:list_book_search", args=(list_.pk,)), {"q": "Book"}
        )
        self.assertNotContains(response, "Book 0")
        self.assertContains(response, "Book 1")
        self.assertContains(response, "Book 2")

    def test_book_search_empty_query_returns_nothing(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        response = self.client.get(reverse("library:list_book_search", args=(list_.pk,)))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Book")

    def test_unknown_list_is_404(self):
        from django.urls import reverse

        self.assertEqual(self.client.get(reverse("library:list_detail", args=(999,))).status_code, 404)

    def test_detail_page_has_reorder_hooks(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:2])
        response = self.client.get(reverse("library:list_detail", args=(list_.pk,)))
        self.assertContains(response, "library/js/sortable.min.js")
        # the script rewrites the trailing "/books/0/move" with the moved book's id
        self.assertContains(
            response, f'data-move-url="{reverse("library:list_move_book", args=(list_.pk, 0))}"'
        )
        self.assertContains(response, 'class="drag-handle"', count=2)
        self.assertContains(response, f'data-book-id="{self.ids[0]}"')

    def test_book_list_has_selection_ui_with_lists(self):
        from django.urls import reverse
        from library.services import lists

        lists.create_list("Sci-fi")
        response = self.client.get(reverse("library:book_list"))
        self.assertContains(response, 'class="book-select"', count=3)
        self.assertContains(response, f'value="{self.ids[0]}"')
        self.assertContains(response, 'name="list_id"')
        self.assertContains(response, ">Sci-fi</option>")
        self.assertContains(response, reverse("library:list_add_books"))

    def test_book_list_htmx_partial_has_checkboxes_but_no_bar(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_list"), HTTP_HX_REQUEST="true")
        self.assertContains(response, 'class="book-select"', count=3)
        self.assertNotContains(response, 'name="list_id"')

    def _review(self, book, rating):
        from datetime import date
        from library.models import Review

        return Review.objects.create(book=book, date_read=date(2024, 1, 1), rating=rating)

    def _detail(self, list_):
        from django.urls import reverse

        return self.client.get(reverse("library:list_detail", args=(list_.pk,)))

    def test_detail_shows_average_rating_stars_like_main_listing(self):
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        self._review(self.books[0], 4)
        self._review(self.books[0], 5)  # avg 4.5 -> 4 whole stars, as in the main listing
        self._review(self.books[1], None)  # read but unrated -> no stars
        # books[2] is unread -> no stars

        html = self._detail(list_).content.decode()
        rows = html.split('class="event list-item')[1:]
        stars = [row.split('list-item-rating">')[1].split("</small>")[0].strip() for row in rows]
        self.assertEqual(stars, ["⭑⭑⭑⭑", "", ""])

    def test_detail_shows_other_lists_for_each_book(self):
        from library.services import lists

        current, zeta, alpha = (lists.create_list(n) for n in ("Current", "Zeta", "Alpha"))
        lists.add_books(current, self.ids[:2])
        lists.add_books(zeta, self.ids[:1])
        lists.add_books(alpha, self.ids[:1])

        response = self._detail(current)
        content = response.content.decode()
        self.assertEqual(content.count("also in lists:"), 1)  # only the first book is elsewhere
        self.assertContains(response, f'href="/library/lists/{alpha.pk}">Alpha</a>')
        self.assertContains(response, f'href="/library/lists/{zeta.pk}">Zeta</a>')
        self.assertLess(content.index(">Alpha</a>"), content.index(">Zeta</a>"))  # sorted by name

    def test_detail_does_not_list_current_list_as_other(self):
        from library.services import lists

        current = lists.create_list("Current")
        lists.add_books(current, self.ids)
        response = self._detail(current)
        self.assertNotContains(response, "also in lists:")

    def test_detail_query_count_does_not_grow_with_books(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from library.services import lists

        other = lists.create_list("Other")
        small, big = lists.create_list("Small"), lists.create_list("Big")
        lists.add_books(small, self.ids[:1])
        lists.add_books(big, self.ids)
        lists.add_books(other, self.ids)
        for book in self.books:
            self._review(book, 3)

        with CaptureQueriesContext(connection) as small_ctx:
            self._detail(small)
        with CaptureQueriesContext(connection) as big_ctx:
            self._detail(big)
        self.assertEqual(len(small_ctx), len(big_ctx))

    def test_book_detail_shows_lists_the_book_is_in(self):
        from django.urls import reverse
        from library.services import lists

        zeta, alpha, unrelated = (lists.create_list(n) for n in ("Zeta", "Alpha", "Unrelated"))
        lists.add_books(zeta, self.ids[:1])
        lists.add_books(alpha, self.ids[:1])
        lists.add_books(unrelated, self.ids[1:])

        response = self.client.get(reverse("library:book_detail", args=(self.ids[0],)))
        content = response.content.decode()
        self.assertContains(response, "In lists:")
        self.assertContains(response, f'href="{reverse("library:list_detail", args=(alpha.pk,))}">Alpha</a>')
        self.assertContains(response, f'href="{reverse("library:list_detail", args=(zeta.pk,))}">Zeta</a>')
        self.assertLess(content.index(">Alpha</a>"), content.index(">Zeta</a>"))  # sorted by name
        self.assertNotContains(response, f'href="{reverse("library:list_detail", args=(unrelated.pk,))}"')

    def test_book_detail_has_remove_from_list_control(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[:1])
        response = self.client.get(reverse("library:book_detail", args=(self.ids[0],)))
        self.assertContains(
            response,
            f'hx-post="{reverse("library:book_remove_from_list", args=(self.ids[0], list_.pk))}"',
        )

    def test_book_detail_offers_only_lists_the_book_is_not_in(self):
        from django.urls import reverse
        from library.services import lists

        member, other = lists.create_list("Member"), lists.create_list("Other")
        lists.add_books(member, self.ids[:1])
        response = self.client.get(reverse("library:book_detail", args=(self.ids[0],)))
        self.assertEqual([l.pk for l in response.context["available_lists"]], [other.pk])
        self.assertContains(response, f'<option value="{other.pk}">Other</option>')
        self.assertNotContains(response, f'<option value="{member.pk}">')

    def test_add_to_existing_list_from_book_page(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids[1:2])
        response = self.client.post(
            reverse("library:book_add_to_list", args=(self.ids[0],)),
            {"list_id": list_.pk},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response["HX-Refresh"], "true")
        self.assertEqual(self._order(list_), [self.ids[1], self.ids[0]])

    def test_add_to_new_list_from_book_page(self):
        from django.urls import reverse
        from library.models import List

        self.client.post(
            reverse("library:book_add_to_list", args=(self.ids[0],)),
            {"list_id": "", "new_list_name": "  Fresh List "},
        )
        list_ = List.objects.get(slug="fresh-list")
        self.assertEqual(list_.name, "Fresh List")
        self.assertEqual(self._order(list_), [self.ids[0]])

    def test_add_to_list_from_book_page_is_idempotent(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        url = reverse("library:book_add_to_list", args=(self.ids[0],))
        for _ in range(2):
            self.client.post(url, {"list_id": list_.pk})
        self.assertEqual(self._order(list_), [self.ids[0]])

    def test_add_to_list_from_book_page_rejects_bad_input(self):
        from django.urls import reverse
        from library.models import List

        url = reverse("library:book_add_to_list", args=(self.ids[0],))
        self.assertEqual(self.client.post(url, {}).status_code, 400)
        self.assertEqual(self.client.post(url, {"new_list_name": "   "}).status_code, 400)
        self.assertEqual(self.client.post(url, {"list_id": "abc"}).status_code, 400)
        self.assertEqual(self.client.post(url, {"list_id": "999"}).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 405)
        missing_book = reverse("library:book_add_to_list", args=(99999,))
        self.assertEqual(self.client.post(missing_book, {"list_id": "1"}).status_code, 404)
        self.assertFalse(List.objects.exists())

    def test_remove_from_list_on_book_page_keeps_other_memberships(self):
        from django.urls import reverse
        from library.services import lists

        keep, drop = lists.create_list("Keep"), lists.create_list("Drop")
        for l in (keep, drop):
            lists.add_books(l, self.ids[:2])

        response = self.client.post(
            reverse("library:book_remove_from_list", args=(self.ids[0], drop.pk)),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Refresh"], "true")
        self.assertEqual(self._order(drop), [self.ids[1]])
        self.assertEqual(self._order(keep), self.ids[:2])

    def test_remove_from_list_on_book_page_requires_post_and_existing_list(self):
        from django.urls import reverse
        from library.services import lists

        list_ = lists.create_list("L")
        url = reverse("library:book_remove_from_list", args=(self.ids[0], list_.pk))
        self.assertEqual(self.client.get(url).status_code, 405)
        missing = reverse("library:book_remove_from_list", args=(self.ids[0], 999))
        self.assertEqual(self.client.post(missing).status_code, 404)

    def test_book_detail_omits_in_lists_when_book_is_in_none(self):
        from django.urls import reverse

        response = self.client.get(reverse("library:book_detail", args=(self.ids[0],)))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "In lists:")
