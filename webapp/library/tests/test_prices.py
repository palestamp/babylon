from datetime import date

from django.test import TestCase
from django.urls import reverse

from library.forms import BookForm
from library.services.book_events import BookPurchaseEvent, get_book_events

from .factories import make_book


class EuroPriceTests(TestCase):
    def test_euros_typed_are_cents_kept_and_shown_as_euros_again(self) -> None:
        for typed, cents, shown in (
            ("12.50", 1250, "12.50"),
            ("15", 1500, "15.00"),
            ("0", 0, "0.00"),
            ("", None, None),
        ):
            with self.subTest(typed=typed):
                form = BookForm({"purchase_date": "2024-01-01", "purchase_price": typed})

                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.cleaned_data["purchase_price"], cents)
                again = BookForm(instance=form.instance)
                self.assertEqual(again["purchase_price"].value(), shown)

    def test_more_than_cents_or_less_than_nothing_is_refused(self) -> None:
        for typed in ("1.234", "-1", "12,50"):
            with self.subTest(typed=typed):
                self.assertIn("purchase_price", BookForm({"purchase_price": typed}).errors)

    def test_an_unchanged_price_is_no_change(self) -> None:
        book = make_book(purchase_date=date(2024, 1, 1), purchase_price=1250)
        form = BookForm({"purchase_date": "2024-01-01", "purchase_price": "12.50"}, instance=book)

        self.assertNotIn("purchase_price", form.changed_data)

    def test_a_gift_and_an_unknown_price_are_both_in_the_history(self) -> None:
        for price in (0, None):
            with self.subTest(price=price):
                book = make_book(purchase_date=date(2024, 1, 1), purchase_price=price)

                (event,) = get_book_events(book)

                assert isinstance(event, BookPurchaseEvent)
                self.assertEqual(event.purchase_price, price)

    def test_the_book_page_says_nothing_for_an_unknown_price_and_zero_for_a_gift(self) -> None:
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_superuser("u", password="p"))
        for price, said in ((0, "0.00€"), (None, None)):
            with self.subTest(price=price):
                book = make_book(purchase_date=date(2024, 1, 1), purchase_price=price)

                response = self.client.get(reverse("library:book_detail", args=(book.pk,)))

                self.assertContains(response, "Purchased")
                if said:
                    self.assertContains(response, said)
                else:
                    self.assertNotContains(response, "€")
