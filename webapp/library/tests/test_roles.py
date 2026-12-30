"""What each library role may open: the two groups of `library.access`, route by route, and what their pages show."""

from datetime import date
from unittest.mock import patch

from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase
from django.urls import reverse

from library.access import GROUPS, TENANT_GROUP, VISITOR_GROUP
from library.models import Work

from .factories import make_book, make_list, make_review, read_work


def member(username: str, group: str) -> User:
    user = User.objects.create_user(username, password="pw")
    user.groups.add(Group.objects.get(name=group))
    return user


class GroupsTests(TestCase):
    def test_each_group_holds_exactly_its_permissions(self) -> None:
        for name, codenames in GROUPS.items():
            with self.subTest(group=name):
                group = Group.objects.get(name=name)
                self.assertEqual(
                    set(group.permissions.values_list("content_type__app_label", "codename")),
                    {("library", codename) for codename in codenames},
                )


class RouteMatrixTests(TestCase):
    """Every library route as a visitor, a tenant and the owner: refused (403) or not."""

    def setUp(self) -> None:
        self.owner = User.objects.create_superuser("owner", password="pw")
        self.book = make_book("Shared", purchase_date=date(2024, 1, 1))
        self.work = Work.objects.create(book=self.book, title="Part")

    def routes(self, user: User) -> dict[str, tuple[str, str]]:
        """name -> (method, url), with this person's own list (a list is reached only by its owner)."""
        list_ = make_list(f"Mine {user.pk}", [self.book], user=user)
        b, w, lst = self.book.pk, self.work.pk, list_.pk
        return {
            "book_list": ("get", reverse("library:book_list")),
            "book_detail": ("get", reverse("library:book_detail", args=[b])),
            "recommendations": ("get", reverse("library:book_recommendations", args=[b])),
            "generate_recommendations": ("post", reverse("library:generate_recommendations", args=[b])),
            "book_new": ("get", reverse("library:book_new")),
            "book_edit": ("get", reverse("library:book_edit", args=[b])),
            "review_add": ("get", reverse("library:review_add", args=[b])),
            "review_delete": ("post", reverse("library:review_delete", args=[b, 0])),
            "works_manage": ("get", reverse("library:works_manage", args=[b])),
            "work_add": ("post", reverse("library:work_add", args=[b])),
            "works_lookup": ("post", reverse("library:works_lookup", args=[b])),
            "works_scan": ("post", reverse("library:works_scan", args=[b])),
            "works_import": ("post", reverse("library:works_import", args=[b])),
            "work_pages": ("patch", reverse("library:work_update_pages", args=[w])),
            "work_toggle_read": ("patch", reverse("library:work_toggle_read", args=[w])),
            "work_date_read": ("patch", reverse("library:work_update_date_read", args=[w])),
            "stats": ("get", reverse("library:library_cost_graph")),
            "list_index": ("get", reverse("library:list_index")),
            "list_detail": ("get", reverse("library:list_detail", args=[lst])),
            "list_create": ("post", reverse("library:list_create")),
            "list_rename": ("post", reverse("library:list_rename", args=[lst])),
            "book_add_to_list": ("post", reverse("library:book_add_to_list", args=[b])),
            # last: deleting
            "list_delete": ("post", reverse("library:list_delete", args=[lst])),
            "work_delete": ("delete", reverse("library:work_delete", args=[b, w])),
            "book_delete": ("delete", reverse("library:book_delete", args=[b])),
        }

    def refused(self, user: User) -> set[str]:
        self.client.force_login(user)
        refused = set()
        with (
            patch("library.views.works.find_works", return_value=([], None)),
            patch("library.views.works.scan_works", return_value=([], None)),
            patch("library.views.books.SemanticRecommender"),
        ):
            for name, (method, url) in self.routes(user).items():
                if getattr(self.client, method)(url).status_code == 403:
                    refused.add(name)
        return refused

    READING = {
        "review_add",
        "review_delete",
        "work_toggle_read",
        "work_date_read",
        "list_index",
        "list_detail",
        "list_create",
    }
    READING |= {"list_rename", "book_add_to_list", "list_delete"}

    def test_a_visitor_only_browses(self) -> None:
        browsing = {"book_list", "book_detail", "recommendations"}
        self.assertEqual(self.refused(member("v", VISITOR_GROUP)), set(self.routes(self.owner)) - browsing)

    def test_a_tenant_adds_and_edits_but_never_deletes(self) -> None:
        self.assertEqual(self.refused(member("t", TENANT_GROUP)), {"book_delete", "work_delete"})

    def test_the_owner_is_refused_nothing(self) -> None:
        self.assertEqual(self.refused(self.owner), set())

    def test_the_api_is_the_owners_only(self) -> None:
        for user in (member("v", VISITOR_GROUP), member("t", TENANT_GROUP)):
            self.client.force_login(user)
            response = self.client.post(
                reverse("library:graphql"), '{"query": "{ lists { name } }"}', content_type="application/json"
            )
            self.assertEqual(response.status_code, 403, user.username)


class PagesTests(TestCase):
    """What each role sees: the owner's reading never reaches a visitor or a tenant."""

    def setUp(self) -> None:
        self.owner = User.objects.create_superuser("owner", password="pw")
        self.book = make_book("Shared", purchase_date=date(2024, 1, 1), number_of_pages=100)
        make_review(self.book, date_read=date(2024, 2, 1), rating=5, review="Owner's secret opinion", user=self.owner)
        make_list("Owner Shelf", [self.book], user=self.owner)
        read_work(Work.objects.create(book=self.book, title="Part", number_of_pages=40), user=self.owner)

    def page(self, user: User, url: str) -> str:
        self.client.force_login(user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return response.content.decode()

    def test_a_visitor_sees_the_catalogue_without_reading_data_or_controls(self) -> None:
        visitor = member("v", VISITOR_GROUP)
        for url in (reverse("library:book_list"), reverse("library:book_detail", args=[self.book.pk])):
            html = self.page(visitor, url)
            self.assertIn("Shared", html)
            for hidden in ("Owner&#x27;s secret opinion", "Owner Shelf", "owner-shelf", "⭑", ">lists<", ">graphs<"):
                self.assertNotIn(hidden, html, (url, hidden))
            for control in ("log a read", "book-menu", ">add<"):
                self.assertNotIn(control, html, (url, control))

    def test_a_tenant_sees_her_own_reading_and_no_delete(self) -> None:
        tenant = member("t", TENANT_GROUP)
        make_review(self.book, date_read=date(2024, 3, 1), rating=3, review="Tenant's own view", user=tenant)
        html = self.page(tenant, reverse("library:book_detail", args=[self.book.pk]))
        self.assertIn("Tenant&#x27;s own view", html)
        self.assertNotIn("Owner&#x27;s secret opinion", html)
        self.assertNotIn("Owner Shelf", html)
        self.assertIn("log a reread", html)
        self.assertNotIn("book_delete", html)
        self.assertNotIn(reverse("library:book_delete", args=[self.book.pk]), html)

    def test_library_stats_without_reads_of_ones_own_say_nothing_about_reading(self) -> None:
        user = User.objects.create_user("bookkeeper", password="pw")
        for codename in ("open_library", "view_library_stats"):
            user.user_permissions.add(Permission.objects.get(codename=codename))
        html = self.page(user, reverse("library:library_cost_graph"))
        self.assertIn("<dt>Owned</dt>", html)
        for text in ("<dt>Read</dt>", "% read", "Unread", "Pace", "Projected"):
            self.assertNotIn(text, html)

    def test_a_tenants_stats_are_her_reading_only(self) -> None:
        tenant = member("t", TENANT_GROUP)
        self.client.force_login(tenant)
        response = self.client.get(reverse("library:library_cost_graph"))
        self.assertTrue(response.context["reading_section"])
        self.assertFalse(response.context["library_section"])
        self.assertNotIn("shelf_chart_data", response.context)
        self.assertEqual(response.context["yearly_chart_data"], [])  # the owner's read isn't hers
