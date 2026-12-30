from datetime import date

from django.test import TestCase
from django.urls import reverse

from library.models import Book, List
from library.services import lists
from library.services.book_search import QUICK_FILTERS

from .factories import make_book, make_list, make_review, owner
from .test_task_progress import person

NEXT_READS = next(query for label, query, _ in QUICK_FILTERS if label == "next reads")


class ListOrderTests(TestCase):
    def setUp(self) -> None:
        self.client.force_login(owner())
        self.books = [make_book(title=title, purchase_date=date(2024, 1, 1)) for title in ("C", "A", "D", "B")]
        self.list = make_list("Next reads", self.books)

    def titles(self, query: str = NEXT_READS, reader: int | None = None) -> str:
        return "".join(book.title or "" for book in Book.objects.search(query, reader or owner().pk))

    def test_the_shortcut_follows_the_list_as_it_changes(self) -> None:
        self.assertEqual(self.titles(), "CADB")
        lists.move_book(self.list, self.books[3].pk, before_id=self.books[0].pk)
        self.assertEqual(self.titles(), "BCAD")

        make_review(self.books[3], date_read=date(2024, 5, 1))
        Book.objects.filter(pk=self.books[0].pk).update(sale_date=date(2024, 5, 1), sale_price=100)
        self.assertEqual(self.titles(), "AD")
        self.assertEqual(self.list.assignments.count(), 4)

    def test_direction_and_the_first_list_that_is_wanted(self) -> None:
        make_list("Other", [self.books[1], self.books[0]])
        self.assertEqual(self.titles("@next-reads #by:list #desc"), "BDAC")
        self.assertEqual(self.titles("~@next-reads | @other #by:list"), "AC")

    def test_each_person_has_their_own_order(self) -> None:
        other = person("other")
        make_list("Next reads", list(reversed(self.books)), user=other)
        self.assertEqual(self.titles(reader=other.pk), "BDAC")

    def test_without_a_list_to_follow_it_shuffles(self) -> None:
        for query in ("#by:list", "~@next-reads #by:list", "@next-reads #by:list"):
            with self.subTest(query=query):
                list(Book.objects.search(query, None))
        self.assertEqual(sorted(self.titles("#by:list")), ["A", "B", "C", "D"])

    def test_the_results_lead_to_the_list_and_back(self) -> None:
        response = self.client.get(reverse("library:book_list"), {"search": NEXT_READS})
        self.assertContains(response, "4 books found, in your order")
        self.assertContains(response, reverse("library:list_detail", args=[self.list.pk]))
        self.assertContains(response, "%23by%3Arandom")

        page = self.client.get(reverse("library:list_detail", args=[self.list.pk]))
        self.assertContains(page, "4 to read</a>")
        for book in self.books:
            make_review(book, date_read=date(2024, 5, 1))
        self.assertNotContains(self.client.get(reverse("library:list_detail", args=[self.list.pk])), "to read</a>")
        self.assertContains(self.client.get(reverse("library:book_list"), {"search": NEXT_READS}), "whole list")


class AddingTests(TestCase):
    def test_an_add_brings_back_the_lists_and_the_books_chips(self) -> None:
        self.client.force_login(owner())
        book, other = make_book(title="Dune"), make_book(title="Emma")
        make_list("Shelf", [book])

        for _ in range(2):  # the second time it is there already
            response = self.client.post(
                reverse("library:list_add_books"),
                {"book_ids": [book.pk], "new_list_name": "", "list_id": self.new_list()},
            )
            self.assertContains(response, 'id="list-picker"')
            self.assertContains(response, f'id="lists-{book.pk}"')
            self.assertContains(response, "<span>Fresh</span>")
            self.assertContains(response, "<span>Shelf</span>")
            self.assertNotContains(response, f'id="lists-{other.pk}"')
            self.assertIn("listChosen", response["HX-Trigger-After-Settle"])
        self.assertEqual(book.list_assignments.count(), 2)

    def new_list(self) -> int:
        return List.objects.get_or_create(user=owner(), name="Fresh")[0].pk
