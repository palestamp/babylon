from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from unittest.mock import Mock
from unittest.mock import patch


class TestLists(TestCase):
    def setUp(self):
        from library.models import Book

        self.books = [
            self._make_book(f"Book {i}") for i in range(4)
        ]
        self.ids = [b.id for b in self.books]

    def _make_book(self, title):
        from library.models import Book

        book = Book(title=title, author="Author", description="")
        book.save(image_link_changed=False, generate_embedding=False)
        return book

    def _order(self, list_):
        return [a.book_id for a in list_.ordered_assignments()]

    def test_add_books_appends_in_order(self):
        from library.services import lists

        list_ = lists.create_list("Favourites")
        self.assertEqual(lists.add_books(list_, self.ids), 4)
        self.assertEqual(self._order(list_), self.ids)

    def test_add_books_is_idempotent(self):
        from library.services import lists

        list_ = lists.create_list("Favourites")
        lists.add_books(list_, self.ids[:2])
        self.assertEqual(lists.add_books(list_, self.ids[:3]), 1)
        self.assertEqual(self._order(list_), self.ids[:3])

    def test_book_can_be_in_many_lists(self):
        from library.services import lists

        a, b = lists.create_list("A"), lists.create_list("B")
        lists.add_books(a, self.ids)
        lists.add_books(b, self.ids[:1])
        self.assertEqual(self.books[0].list_assignments.count(), 2)

    def test_move_book_to_top_middle_bottom(self):
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        b0, b1, b2, b3 = self.ids

        lists.move_book(list_, b3, before_id=b0)
        self.assertEqual(self._order(list_), [b3, b0, b1, b2])

        lists.move_book(list_, b3, after_id=b1)
        self.assertEqual(self._order(list_), [b0, b1, b3, b2])

        lists.move_book(list_, b0, after_id=b2)
        self.assertEqual(self._order(list_), [b1, b3, b2, b0])

    def test_move_book_requires_exactly_one_anchor(self):
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        with self.assertRaises(ValueError):
            lists.move_book(list_, self.ids[0])
        with self.assertRaises(ValueError):
            lists.move_book(list_, self.ids[0], before_id=self.ids[1], after_id=self.ids[2])

    def test_remove_book_keeps_book(self):
        from library.models import Book
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        lists.remove_book(list_, self.ids[1])
        self.assertEqual(self._order(list_), [self.ids[0], self.ids[2], self.ids[3]])
        self.assertTrue(Book.objects.filter(pk=self.ids[1]).exists())

    def test_delete_list_keeps_books_and_other_lists(self):
        from library.models import Book, List, ListAssignment
        from library.services import lists

        doomed, other = lists.create_list("Doomed"), lists.create_list("Other")
        lists.add_books(doomed, self.ids)
        lists.add_books(other, self.ids[:2])

        doomed.delete()

        self.assertEqual(Book.objects.count(), 4)
        self.assertTrue(List.objects.filter(pk=other.pk).exists())
        self.assertEqual(ListAssignment.objects.count(), 2)
        self.assertEqual(self._order(other), self.ids[:2])

    def test_delete_book_removes_only_its_assignments(self):
        from library.models import List
        from library.services import lists

        list_ = lists.create_list("L")
        lists.add_books(list_, self.ids)
        self.books[0].delete()
        self.assertTrue(List.objects.filter(pk=list_.pk).exists())
        self.assertEqual(self._order(list_), self.ids[1:])


class TestListSlugs(TestCase):
    def test_slug_derived_from_name(self):
        from library.services import lists

        self.assertEqual(lists.create_list("Weird Fiction").slug, "weird-fiction")

    def test_slug_collision_gets_numeric_suffix(self):
        from library.services import lists

        first = lists.create_list("Sci-Fi")
        second = lists.create_list("Sci Fi")
        self.assertEqual((first.slug, second.slug), ("sci-fi", "sci-fi-2"))

    def test_rename_reslugs_even_with_update_fields(self):
        from library.services import lists

        list_ = lists.create_list("Old Name")
        list_.name = "New Name"
        list_.save(update_fields=["name"])
        list_.refresh_from_db()
        self.assertEqual(list_.slug, "new-name")

    def test_resaving_does_not_change_own_slug(self):
        from library.services import lists

        list_ = lists.create_list("Horror")
        list_.save()
        self.assertEqual(list_.slug, "horror")

    def test_unsluggable_name_gets_fallback(self):
        from library.services import lists

        self.assertEqual(lists.create_list("!!!").slug, "list")


class TestTagsToListsMigration(TestCase):
    def setUp(self):
        import importlib

        self.migration = importlib.import_module("library.migrations.0022_tags_to_lists")

    def test_tag_to_name_keeps_leading_digits_intact(self):
        self.assertEqual(self.migration.tag_to_name("#19th-century"), "19th Century")
        self.assertEqual(self.migration.tag_to_name("#weird-fiction"), "Weird Fiction")
        self.assertEqual(self.migration.tag_to_name("#German-idealism"), "German Idealism")

    def test_strip_tags_removes_leading_tag_line(self):
        text = "#fiction #horror #4s\nA story about #things."
        self.assertEqual(self.migration.strip_tags(text), "A story about .")

    def test_collect_tags_skips_reserved_and_merges_case(self):
        tags = self.migration.collect_tags(
            [
                (1, "#fiction #5s #read"),
                (2, "#Fiction #German-idealism"),
                (3, None),
            ]
        )
        self.assertEqual(dict(tags), {"#fiction": {1, 2}, "#german-idealism": {2}})

    def _run(self, forward=True):
        from django.apps import apps

        fn = self.migration.tags_to_lists if forward else self.migration.lists_to_tags
        fn(apps, None)

    def _book(self, title, description):
        from library.models import Book

        book = Book(title=title, author="A", description=description)
        book.save(image_link_changed=False, generate_embedding=False)
        return book

    def test_forward_creates_lists_for_shared_tags_only_and_strips_descriptions(self):
        from library.models import Book, List

        a = self._book("A", "#fiction #horror #5s\nText A")
        b = self._book("B", "#fiction #solo\nText B")
        c = self._book("C", "#horror\nText C")

        self._run()

        self.assertEqual(set(List.objects.values_list("slug", flat=True)), {"fiction", "horror"})
        self.assertEqual({x.pk for x in List.objects.get(slug="fiction").books.all()}, {a.pk, b.pk})
        self.assertEqual({x.pk for x in List.objects.get(slug="horror").books.all()}, {a.pk, c.pk})
        self.assertEqual(
            list(Book.objects.order_by("title").values_list("description", flat=True)),
            ["Text A", "Text B", "Text C"],
        )

    def test_forward_merges_into_existing_list_and_keeps_its_order(self):
        from library.models import List
        from library.services import lists

        existing = lists.create_list("Southern Gothic")
        first = self._book("First", "")
        lists.add_books(existing, [first.pk])
        a = self._book("A", "#southern-gothic")
        b = self._book("B", "#southern-gothic")

        self._run()

        self.assertEqual(List.objects.count(), 1)
        self.assertEqual(
            [x.book_id for x in existing.ordered_assignments()], [first.pk, a.pk, b.pk]
        )

    def test_reverse_prepends_list_slugs(self):
        from library.services import lists

        book = self._book("A", "Text")
        for name in ("Zeta", "Alpha"):
            lists.add_books(lists.create_list(name), [book.pk])

        self._run(forward=False)

        book.refresh_from_db()
        self.assertEqual(book.description, "#alpha #zeta\nText")


class TestBulkWrites(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("bw", password="p"))

    def _book(self, title="Book"):
        from library.models import Book

        book = Book(title=title, author="Author", description="")
        book.save(image_link_changed=False, generate_embedding=False)
        return book

    def test_add_books_query_count_is_constant(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from library.services import lists

        def run(n):
            list_ = lists.create_list(f"L{n}")
            ids = [self._book(f"B{n}-{i}").id for i in range(n)]
            with CaptureQueriesContext(connection) as ctx:
                with patch.object(lists, "refresh_embeddings"):
                    lists.add_books(list_, ids)
            return len(ctx), [a.book_id for a in list_.ordered_assignments()], ids

        small, order_small, ids_small = run(2)
        big, order_big, ids_big = run(12)
        self.assertEqual(small, big)
        self.assertLessEqual(big, 5)
        self.assertEqual(order_small, ids_small)
        self.assertEqual(order_big, ids_big)

    def test_add_books_ignores_duplicate_ids(self):
        from library.services import lists

        list_ = lists.create_list("Dups")
        book = self._book()
        with patch.object(lists, "refresh_embeddings"):
            self.assertEqual(lists.add_books(list_, [book.id, book.id]), 1)

    def test_works_import_orders_updates_and_is_constant_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from library.models import Work

        book = self._book()
        old = Work.objects.create(book=book, title="Old", position=0)
        keep = Work.objects.create(book=book, title="Keep", position=1, number_of_pages=5)
        titles = ["Keep", "New A", "New B", "keep", "New C", "New D"]
        data = {
            "title": titles,
            "pages": ["10", "1", "2", "", "3", "4"],
            "selected": [str(i) for i in range(len(titles))],
        }
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.post(reverse("library:works_import", args=(book.pk,)), data)
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(len(ctx), 12)
        works = list(book.works.all())
        self.assertEqual(
            [w.title for w in works], ["Keep", "New A", "New B", "New C", "New D", "Old"]
        )
        self.assertEqual([w.position for w in works], list(range(6)))
        keep.refresh_from_db()
        self.assertEqual(keep.number_of_pages, 10)
        old.refresh_from_db()
        self.assertEqual(old.position, 5)

    def test_works_import_is_atomic(self):
        from library.models import Work

        book = self._book()
        Work.objects.create(book=book, title="Old")
        data = {"title": ["New"], "pages": [""], "selected": ["0"]}
        with patch("library.views.Work.objects.bulk_update", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("library:works_import", args=(book.pk,)), data)
        self.assertEqual([w.title for w in book.works.all()], ["Old"])

    def test_work_add_positions_after_last(self):
        book = self._book()
        url = reverse("library:work_add", args=(book.pk,))
        for title in ("A", "B"):
            self.client.post(url, {"title": title})
        self.assertEqual([(w.title, w.position) for w in book.works.all()], [("A", 0), ("B", 1)])

    def test_generate_embeddings_cursor_visits_each_book_once(self):
        from django.core.management import call_command

        books = [self._book(f"E{i}") for i in range(5)]
        seen = []

        class FakeEmbedder:
            model_version = "m"

            def __init__(self, api_key=None):
                pass

            def generate_embeddings_batch(self, batch):
                from library.models import BookEmbedding

                for book in batch:
                    seen.append(book.pk)
                    emb = BookEmbedding(book=book, model_version="m")
                    emb.set_vector([1.0, 0.0])
                    emb.save()
                return len(batch)

        with patch("library.management.commands.generate_embeddings.BookEmbedder", FakeEmbedder):
            call_command("generate_embeddings", batch_size=2, stdout=Mock())
        self.assertEqual(seen, sorted(b.pk for b in books))
