from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from library.tests.factories import make_book, owner


class TestBookEditView(TestCase):
    """Characterisation tests for book_edit: they pin the behaviour of the
    view (and of applying the form to the model), independent of how the
    cleaned data is assigned."""

    FORM_FIELDS = [
        "isbn",
        "title",
        "description",
        "author",
        "publisher",
        "publish_year",
        "first_publish_year",
        "language_code",
        "number_of_pages",
        "goodreads_id",
        "image_link",
        "purchase_date",
        "purchase_price",
        "sale_date",
        "sale_price",
    ]

    def setUp(self):
        from library.models import Book, List, Review

        patchers = [
            patch("library.services.book_updates.refresh_cover"),
            patch("library.services.book_updates.refresh_embedding"),
        ]
        self.refresh_cover, self.embed = [p.start() for p in patchers]
        for p in patchers:
            self.addCleanup(p.stop)

        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.book = Book(
            isbn="9780000000001",
            title="Old title",
            author="Old Author",
            description="Old description",
            publisher="Old Pub",
            publish_year=2001,
            first_publish_year=1999,
            language_code="en",
            number_of_pages=100,
            goodreads_id="42",
            image_link="https://example.com/old.jpg",
            image_border_color="aabbcc",
            purchase_date=date(2023, 1, 1),
            purchase_price=1000,
            sale_date=date(2023, 6, 1),
            sale_price=400,
        )
        self.book.save()
        self.other = Book(title="Other", author="Someone", description="")
        self.other.save()

        Review.objects.create(book=self.book, date_read=date(2023, 2, 1), rating=4, user=owner())
        self.book.works.create(title="A work")
        self.list = List.objects.create(name="Shelf", user=owner())
        self.list.books.add(self.book)
        self.url = reverse("library:book_edit", args=(self.book.pk,))

    def _data(self, **overrides):
        """Full form payload mirroring the book's current values."""
        data = {name: getattr(self.book, name) for name in self.FORM_FIELDS}
        data["revision"] = self._reload().updated_at.isoformat()  # as a form just opened would say
        data.update(overrides)
        for name in ("purchase_price", "sale_price"):  # held in cents, typed in euros
            if isinstance(data[name], int):
                data[name] = f"{data[name] / 100:.2f}"
        return {k: ("" if v is None else v.isoformat() if isinstance(v, date) else v) for k, v in data.items()}

    def _post(self, **overrides):
        return self.client.post(self.url, self._data(**overrides))

    def _reload(self):
        from library.models import Book

        return Book.objects.get(pk=self.book.pk)

    def _snapshot(self, book):
        return {name: getattr(book, name) for name in self.FORM_FIELDS + ["image_border_color"]}

    # -- access -------------------------------------------------------------

    def test_login_required(self):

        self.assertEqual(Client().get(self.url).status_code, 302)
        self.assertEqual(Client().post(self.url, self._data()).status_code, 302)
        self.assertEqual(self._reload().title, "Old title")

    def test_unknown_book_is_404(self):
        url = reverse("library:book_edit", args=(999999,))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, self._data()).status_code, 404)

    # -- GET ----------------------------------------------------------------

    def test_get_prefills_every_field(self):
        html = self.client.get(self.url).content.decode()

        for needle in [
            "Old title",
            "Old Author",
            "Old description",
            "Old Pub",
            "9780000000001",
            'value="2001"',
            'value="1999"',
            'value="en"',
            'value="100"',
            'value="42"',
            "https://example.com/old.jpg",
            'value="2023-01-01"',
            'value="10.00"',
            'value="2023-06-01"',
            'value="4.00"',
        ]:
            self.assertIn(needle, html)

    # -- POST: happy path ---------------------------------------------------

    def test_post_updates_every_field_and_redirects(self):
        new = {
            "isbn": "9781111111111",
            "title": "New title",
            "description": "New description",
            "author": "New Author",
            "publisher": "New Pub",
            "publish_year": 2020,
            "first_publish_year": 2010,
            "language_code": "ru",
            "number_of_pages": 250,
            "goodreads_id": "99",
            "image_link": "https://example.com/new.jpg",
            "purchase_date": date(2022, 2, 2),
            "purchase_price": 1500,
            "sale_date": date(2022, 9, 9),
            "sale_price": 700,
        }

        response = self._post(**new)

        self.assertRedirects(
            response,
            reverse("library:book_detail", args=(self.book.pk,)),
            fetch_redirect_response=False,
        )
        saved = self._reload()
        for name, value in new.items():
            self.assertEqual(getattr(saved, name), value, name)

    def test_post_keeps_identity_and_related_data(self):
        from library.models import Book

        before_updated = self._reload().updated_at
        before_other = self._snapshot(Book.objects.get(pk=self.other.pk))

        self._post(title="Changed")

        saved = self._reload()
        self.assertEqual(saved.pk, self.book.pk)
        self.assertGreater(saved.updated_at, before_updated)
        self.assertEqual(saved.reviews.count(), 1)
        self.assertEqual(saved.works.count(), 1)
        self.assertEqual(list(self.list.books.all()), [saved])
        self.assertEqual(Book.objects.count(), 2)
        self.assertEqual(self._snapshot(Book.objects.get(pk=self.other.pk)), before_other)

    def test_post_strips_dashes_from_isbn(self):
        self._post(isbn=" 978-0-11-111111-1 ")
        self.assertEqual(self._reload().isbn, "9780111111111")

    def test_post_ignores_fields_that_are_not_part_of_the_form(self):
        from library.models import Book

        data = self._data(title="Changed")
        data.update(
            {"id": "999999", "pk": "999999", "image_border_color": "ffffff", "updated_at": "2001-01-01", "bogus": "x"}
        )

        response = self.client.post(self.url, data)

        self.assertEqual(response.status_code, 302)
        saved = self._reload()
        self.assertEqual(saved.title, "Changed")
        self.assertEqual(saved.image_border_color, "aabbcc")
        self.assertFalse(Book.objects.filter(pk=999999).exists())
        self.assertFalse(hasattr(saved, "bogus"))

    # -- POST: clearing values ----------------------------------------------

    def test_blank_optional_fields_are_cleared(self):
        self._post(
            publish_year="",
            first_publish_year="",
            number_of_pages="",
            purchase_price="",
            purchase_date="",
            sale_date="",
            sale_price="",
            goodreads_id="",
            isbn="",
        )

        saved = self._reload()
        for name in [
            "publish_year",
            "first_publish_year",
            "number_of_pages",
            "purchase_price",
            "purchase_date",
            "sale_date",
            "sale_price",
        ]:
            self.assertIsNone(getattr(saved, name), name)
        self.assertEqual((saved.goodreads_id, saved.isbn), ("", ""))

    def test_clearing_sale_fields_makes_book_owned_again(self):
        self.assertFalse(self.book.is_owned())

        self._post(sale_date="", sale_price="")

        saved = self._reload()
        self.assertTrue(saved.is_owned())
        self.assertFalse(saved.is_sold())

    def test_setting_sale_fields_sells_the_book(self):
        self._post(sale_date="", sale_price="")
        self._post(sale_date="2024-01-01", sale_price=250)

        saved = self._reload()
        self.assertTrue(saved.is_sold())
        self.assertEqual((saved.sale_date, saved.sale_price), (date(2024, 1, 1), 250))

    # -- POST: invalid input leaves the book untouched ----------------------

    def test_invalid_post_changes_nothing_and_rerenders_with_errors(self):
        before = self._snapshot(self._reload())

        bad_inputs: list[dict[str, object]] = [
            {"number_of_pages": 0},  # below min_value
            {"purchase_price": -5},
            {"publish_year": "not a year"},
            {"purchase_date": "31/31/2023"},
            {"image_link": "not a url"},
            {"language_code": "english"},  # max_length=2
        ]
        for bad in bad_inputs:
            with self.subTest(bad=bad):
                self.refresh_cover.reset_mock()
                response = self._post(title="Should not be saved", **bad)

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "errorlist")
                self.assertEqual(self._snapshot(self._reload()), before)

    def test_inconsistent_sale_is_rejected_with_message(self):
        before = self._snapshot(self._reload())

        cases: dict[str, dict[str, object]] = {
            "set together": {"sale_date": "", "sale_price": 5},
            "purchased before": {"purchase_date": "", "purchase_price": ""},
            "before the purchase": {"sale_date": "2022-01-01"},
        }
        for message, overrides in cases.items():
            with self.subTest(message=message):
                response = self._post(title="Should not be saved", **overrides)

                self.assertEqual(response.status_code, 200)
                self.assertContains(response, message)
                self.assertEqual(self._snapshot(self._reload()), before)

    # -- POST: image handling follows image_link ----------------------------

    def test_unchanged_image_link_does_not_refetch_images(self):
        self._post(title="Changed")

        self.refresh_cover.assert_not_called()
        self.assertEqual(self._reload().image_border_color, "aabbcc")

    def test_changed_image_link_refetches_images(self):
        self._post(image_link="https://example.com/new.jpg")

        self.refresh_cover.assert_called_once()
        self.assertEqual(self._reload().image_link, "https://example.com/new.jpg")

    def test_changed_embedded_field_requests_an_embedding(self):
        self._post(title="Changed")
        self.embed.assert_called_once()

    def test_unchanged_text_does_not_request_an_embedding(self):
        self._post(purchase_price=2000)
        self.embed.assert_not_called()

    # -- property check against the form itself -----------------------------

    def test_saved_book_matches_form_cleaned_data_for_random_payloads(self):
        """For arbitrary payloads: invalid ones change nothing, valid ones
        persist exactly what the form cleaned - for every field."""
        import random

        from library.forms import BookForm

        rng = random.Random(20261017)
        pick = rng.choice
        valid_seen = invalid_seen = 0

        faults: list[dict[str, object]] = [
            {"title": "x" * 501},
            {"author": "x" * 201},
            {"publish_year": "abc"},
            {"number_of_pages": 0},
            {"language_code": "eng"},
            {"goodreads_id": "9" * 33},
            {"image_link": "nope"},
            {"purchase_date": "2023-13-01"},
            {"purchase_price": -1},
            {"sale_price": ""},  # price without date
            {"sale_date": "", "sale_price": 5},  # price without date
            {"purchase_date": "", "purchase_price": ""},  # sale without purchase
            {"sale_date": "2000-01-01"},  # sale before purchase
        ]

        for _ in range(200):
            purchase = date(2020, 1, 1) + timedelta(days=rng.randrange(1000))
            sold = pick([True, False])
            overrides: dict[str, object] = {
                "isbn": pick(["", "978-1-23-456789-0", "9780000000002", " 12 "]),
                "title": pick(["", "T", "Ünïcode title", "x" * 500]),
                "description": pick(["", "d", "multi\nline"]),
                "author": pick(["", "A", "x" * 200]),
                "publisher": pick(["", "P"]),
                "publish_year": pick(["", 1999, 0]),
                "first_publish_year": pick(["", 1500]),
                "language_code": pick(["", "en", "ru"]),
                "number_of_pages": pick(["", 1, 999]),
                "goodreads_id": pick(["", "7"]),
                "image_link": pick(["", "https://example.com/a.jpg"]),
                "purchase_date": purchase,
                "purchase_price": pick([0, 1, 1200]),
                "sale_date": purchase + timedelta(days=rng.randrange(400)) if sold else "",
                "sale_price": pick([0, 300]) if sold else "",
            }
            if rng.random() < 0.35:
                overrides.update(pick(faults))
            data = self._data(**overrides)
            form = BookForm(data)
            before = self._snapshot(self._reload())

            response = self.client.post(self.url, data)
            saved = self._snapshot(self._reload())

            if not form.is_valid():
                invalid_seen += 1
                self.assertEqual(response.status_code, 200, overrides)
                self.assertEqual(saved, before, overrides)
                continue

            valid_seen += 1
            self.assertEqual(response.status_code, 302, overrides)
            for name in self.FORM_FIELDS:
                self.assertEqual(saved[name], form.cleaned_data[name], (name, overrides))
            self.assertEqual(saved["image_border_color"], "aabbcc")

        # the generator must exercise both branches or the check proves little
        self.assertGreater(valid_seen, 80)
        self.assertGreater(invalid_seen, 40)


class StaleBookFormTests(TestCase):
    def setUp(self):
        cover = patch("library.services.book_updates.refresh_cover")
        embedding = patch("library.services.book_updates.refresh_embedding")
        self.refresh_cover, self.refresh_embedding = cover.start(), embedding.start()
        self.addCleanup(cover.stop)
        self.addCleanup(embedding.stop)
        self.client.force_login(get_user_model().objects.create_superuser("u", password="p"))
        self.book = make_book("Dune", "Herbert", number_of_pages=320, publisher="Chilton", description="")
        self.url = reverse("library:book_edit", args=(self.book.pk,))

    def opened(self):
        """What a form opened now would post, untouched."""
        form = self.client.get(self.url).context["form"]
        return {name: form[name].value() or "" for name in form.fields}

    def post(self, data):
        return self.client.post(self.url, data)

    def saved(self):
        self.book.refresh_from_db()
        return self.book.number_of_pages, self.book.publisher

    def test_a_stale_form_changes_nothing_and_keeps_the_draft(self):
        mine = self.opened()
        self.assertEqual(self.post(self.opened() | {"number_of_pages": "375"}).status_code, 302)
        self.refresh_cover.reset_mock()
        self.refresh_embedding.reset_mock()

        response = self.post(mine | {"publisher": "Ace"})

        self.assertEqual((response.status_code, self.saved()), (409, (375, "Chilton")))
        form = response.context["form"]
        self.assertEqual((form["publisher"].value(), form["number_of_pages"].value()), ("Ace", "375"))
        self.assertContains(response, "Saved now: Chilton", status_code=409)
        self.refresh_embedding.assert_not_called()
        self.assertEqual(self.post({n: form[n].value() for n in form.fields}).status_code, 302)
        self.assertEqual(self.saved(), (375, "Ace"))

    def test_the_check_survives_a_validation_error(self):
        mine = self.opened()
        self.post(self.opened() | {"number_of_pages": "375"})

        invalid = self.post(mine | {"number_of_pages": "0"})
        self.assertEqual(invalid.status_code, 200)
        kept = {n: invalid.context["form"][n].value() or "" for n in invalid.context["form"].fields}
        response = self.post(kept | {"number_of_pages": "320"})

        self.assertEqual((response.status_code, self.saved()), (409, (375, "Chilton")))

    def test_a_form_without_a_revision_is_a_conflict_that_keeps_what_was_typed(self):
        old = self.opened() | {"revision": "", "original": "", "publisher": "Ace"}

        response = self.post(old)

        self.assertEqual((response.status_code, self.saved()), (409, (320, "Chilton")))
        self.assertEqual(response.context["form"]["publisher"].value(), "Ace")
