"""Reviews, work reads and lists are each person's own: another's are out of reach (404) and out of sight."""

from datetime import date

from django.contrib.auth.models import Group, User
from django.test import TestCase
from django.urls import reverse

from library.access import TENANT_GROUP
from library.models import Book, List, ListAssignment, Review, Work, WorkRead
from library.services.library_stats import load_finished_reads

from .factories import make_book, make_list, make_review, read_work


class OwnershipTests(TestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_superuser("owner", password="pw")
        self.tenant = User.objects.create_user("tenant", password="pw")
        self.tenant.groups.add(Group.objects.get(name=TENANT_GROUP))
        self.book = make_book("Shared", purchase_date=date(2024, 1, 1), number_of_pages=100)
        self.review = make_review(self.book, date_read=date(2024, 2, 1), rating=5, review="Mine", user=self.owner)
        self.list = make_list("Fiction", [self.book], user=self.owner)
        self.work = read_work(Work.objects.create(book=self.book, title="Part"), date(2024, 2, 1), user=self.owner)
        self.client.force_login(self.tenant)

    def test_another_persons_review_is_not_found_and_unchanged(self) -> None:
        url = reverse("library:review_edit", args=[self.book.pk, self.review.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"date_read": "2025-01-01", "rating": "1"}).status_code, 404)
        delete = reverse("library:review_delete", args=[self.book.pk, self.review.pk])
        self.assertEqual(self.client.post(delete).status_code, 404)
        self.review.refresh_from_db()
        self.assertEqual((self.review.rating, self.review.review), (5, "Mine"))

    def test_a_form_never_changes_another_persons_read(self) -> None:
        Review.objects.filter(pk=self.review.pk).update(submission="seen")
        url = reverse("library:review_add", args=[self.book.pk])
        self.client.post(url, {"date_read": "2025-01-01", "submission": "seen"})
        self.assertEqual(Review.objects.of(self.tenant).count(), 1)
        self.review.refresh_from_db()
        self.assertEqual(self.review.review, "Mine")

    def test_another_persons_list_is_not_found_and_unchanged(self) -> None:
        pk = self.list.pk
        for method, url in [
            ("get", reverse("library:list_detail", args=[pk])),
            ("post", reverse("library:list_rename", args=[pk])),
            ("post", reverse("library:list_delete", args=[pk])),
            ("post", reverse("library:list_remove_book", args=[pk, self.book.pk])),
            ("post", reverse("library:book_remove_from_list", args=[self.book.pk, pk])),
        ]:
            with self.subTest(url=url):
                self.assertEqual(getattr(self.client, method)(url, {"name": "Taken"}).status_code, 404)
        self.list.refresh_from_db()
        self.assertEqual(self.list.name, "Fiction")
        self.assertTrue(ListAssignment.objects.filter(list=self.list, book=self.book).exists())

    def test_adding_to_another_persons_list_is_refused(self) -> None:
        url = reverse("library:book_add_to_list", args=[self.book.pk])
        self.client.post(url, {"list_id": self.list.pk})
        self.assertEqual(ListAssignment.objects.filter(list=self.list).count(), 1)
        self.assertFalse(List.objects.filter(user=self.tenant).exists())

    def test_reading_a_work_is_ones_own(self) -> None:
        self.client.patch(reverse("library:work_set_read", args=[self.work.pk]), "read=true")
        self.assertEqual(
            set(WorkRead.objects.values_list("user__username", "date_read")),
            {("owner", date(2024, 2, 1)), ("tenant", date.today())},
        )
        self.client.patch(reverse("library:work_set_read", args=[self.work.pk]), "read=false")
        self.assertEqual(list(WorkRead.objects.values_list("user__username", flat=True)), ["owner"])

    def test_two_people_may_both_have_a_list_called_fiction(self) -> None:
        theirs = make_list("Fiction", user=self.tenant)
        self.assertEqual((theirs.slug, self.list.slug), ("fiction", "fiction"))

    def test_search_uses_only_ones_own_reading(self) -> None:
        def titles(query: str, user: User) -> list[str]:
            return list(Book.objects.search(query, user.pk).values_list("title", flat=True))

        for query in ("#read", "#5s", "@fiction", "#reviewed"):
            with self.subTest(query=query):
                self.assertEqual(titles(query, self.owner), ["Shared"])
                self.assertEqual(titles(query, self.tenant), [])
        self.assertEqual(titles("#read", self.tenant), [])

    def test_a_reader_without_reading_sees_no_ratings(self) -> None:
        book = Book.objects.search("", None).get()
        self.assertIsNone(book.avg_rating)
        self.assertEqual(Review.objects.of(None).count(), 0)

    def test_finished_reads_are_ones_own(self) -> None:
        self.assertTrue(load_finished_reads(self.owner.pk))
        self.assertEqual(list(load_finished_reads(self.tenant.pk)), [])
