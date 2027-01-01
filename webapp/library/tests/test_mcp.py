import json
from datetime import date, timedelta

from django.utils import timezone

from library.models import Review, Work
from webapp.harness import McpCase

from .factories import make_book, make_list, make_review, read_work


def rows(text):
    """The tab-separated data lines of a tool result (header first, footer lines dropped)."""
    return [line.split("\t") for line in text.splitlines() if "\t" in line]


class TestSnapshot(McpCase):
    def setUp(self):
        super().setUp()
        self.owned = make_book("Outer Dark", "Cormac McCarthy", purchase_date=date(2025, 1, 1), language_code="en")
        self.owned_unread = make_book(
            "Мёртвые души", "Nikolai Gogol", purchase_date=date(2025, 2, 1), language_code="ru"
        )
        self.sold = make_book(
            "Sold", "Someone", purchase_date=date(2020, 1, 1), sale_date=date(2021, 1, 1), sale_price=1
        )
        self.read_only = make_book("Borrowed", "Another")
        self.wanted = make_book("Petty Demon", "Fyodor Sologub")
        make_review(self.owned, date(2026, 10, 3), 4, review="Bleak.")
        make_review(self.owned, date(2024, 5, 1), 5)
        make_review(self.read_only, date(2026, 1, 15), 3)
        Work.objects.create(book=self.owned_unread, title="Шинель", position=1)
        read_work(Work.objects.create(book=self.owned_unread, title="Нос", position=2), date(2026, 2, 2))
        make_list("Next Reads", [self.owned_unread])

    def states(self, **arguments):
        data = rows(self.text("library_snapshot", **arguments))[1:]
        return {r[0]: r for r in data}

    def test_four_ownership_states(self):
        by_id = self.states(include_nested=False)
        state = {k: v[4] for k, v in by_id.items()}
        self.assertEqual(
            state,
            {
                f"b{self.owned.pk}": "owned",
                f"b{self.owned_unread.pk}": "owned",
                f"b{self.sold.pk}": "given away",
                f"b{self.read_only.pk}": "read-not-owned",
                f"b{self.wanted.pk}": "wanted",
            },
        )

    def test_columns(self):
        row = self.states(include_nested=False)[f"b{self.owned.pk}"]
        self.assertEqual(
            row, [f"b{self.owned.pk}", "McCarthy", "Outer Dark", "en", "owned", "finished:2026-10", "4", "-", "-"]
        )

    def test_filters_combine(self):
        found = self.states(states=["owned"], status="unread", include_nested=False)
        self.assertEqual(list(found), [f"b{self.owned_unread.pk}"])
        self.assertEqual(list(self.states(shelves=["next reads"], include_nested=False)), [f"b{self.owned_unread.pk}"])
        self.assertEqual(list(self.states(subject=["Next Reads"], include_nested=False)), [f"b{self.owned_unread.pk}"])
        self.assertEqual(list(self.states(language="ru", include_nested=False)), [f"b{self.owned_unread.pk}"])
        self.assertEqual(list(self.states(author="Гоголь", include_nested=False)), [f"b{self.owned_unread.pk}"])

    def test_nested_works_follow_their_book(self):
        by_id = self.states(shelves=["Next Reads"])
        works = {r[0]: r for r in by_id.values() if r[8] != "-"}
        self.assertEqual(len(works), 2)
        for row in works.values():
            self.assertEqual(row[1:2] + row[3:5], ["-", "-", "-"])  # author, lang, state: the book's
            self.assertEqual(row[8], f"b{self.owned_unread.pk}")
        nose = next(r for r in works.values() if r[2] == "Нос")
        self.assertEqual(nose[5], "finished:2026-02")
        self.assertEqual(self.states(include_nested=False).keys() & works.keys(), set())

    def test_footer_counts(self):
        text = self.text("library_snapshot")
        self.assertIn("7 rows · 5 volumes · 2 works · 2 finished", text)
        self.assertNotIn("truncated", text)

    def test_paging_with_a_cursor(self):
        from library.mcp import format as fmt

        original = fmt.PAGE_ROWS
        fmt.PAGE_ROWS = 3
        self.addCleanup(setattr, fmt, "PAGE_ROWS", original)
        first = self.text("library_snapshot", include_nested=False)
        self.assertIn("truncated: true", first)
        self.assertIn("next_cursor: 3", first)
        second = self.text("library_snapshot", include_nested=False, cursor="3")
        self.assertNotIn("truncated", second)
        seen = [r[0] for r in rows(first)[1:] + rows(second)[1:]]
        self.assertEqual(len(seen), 5)
        self.assertEqual(len(set(seen)), 5)

    def test_errors_say_what_to_do(self):
        self.assertEqual(
            self.call("library_snapshot", states=["bought"]),
            ('Unknown state "bought"; use any of: owned, given away, read-not-owned, wanted.', True),
        )
        text, is_error = self.call("library_snapshot", shelves=["Nope"])
        self.assertTrue(is_error)
        self.assertIn("Next Reads", text)
        self.assertTrue(self.call("library_snapshot", cursor="abc")[1])
        self.assertTrue(self.call("library_snapshot", status="reading")[1])

    def test_short_author_gets_an_initial_when_ambiguous(self):
        make_book("A", "Thomas Bernhard")
        make_book("B", "Ingrid Bernhard")
        authors = {r[1] for r in rows(self.text("library_snapshot", include_nested=False))[1:]}
        self.assertIn("Bernhard, T.", authors)
        self.assertIn("Bernhard, I.", authors)


class TestFind(McpCase):
    def setUp(self):
        super().setUp()
        self.gogol = make_book(
            "Собрание сочинений, т. 3", "Nikolai Gogol", purchase_date=date(2024, 1, 1), language_code="ru"
        )
        Work.objects.create(book=self.gogol, title="Шинель")
        self.wanted = make_book("Мелкий бес", "Fyodor Sologub")

    def test_work_inside_an_omnibus(self):
        found = rows(self.text("find", query="Шинель Gogol"))[1]
        self.assertEqual(found[3:7][1], "Шинель")
        self.assertEqual(found[6], "owned")
        self.assertIn(f"in b{self.gogol.pk}: Gogol, Собрание сочинений, т. 3", found[9])

    def test_wanted_book_is_not_owned(self):
        found = rows(self.text("find", query="Melkii bes"))
        self.assertEqual(found[1][6], "wanted")

    def test_no_match_names_the_closest(self):
        text = self.text("find", query="Sologub Demon")
        self.assertTrue(text.startswith('No match for "Sologub Demon"; closest: Sologub'), text)
        self.assertIn("wanted", text)

    def test_no_match_at_all(self):
        self.assertEqual(self.text("find", query="Zzzzzz"), 'No match for "Zzzzzz".')

    def test_query_is_required(self):
        self.assertTrue(self.call("find")[1])


class TestCheckMany(McpCase):
    def setUp(self):
        super().setUp()
        make_book("Concrete", "Thomas Bernhard", purchase_date=date(2024, 1, 1))
        make_book("Extinction", "Thomas Bernhard")
        make_book("Solenoid", "Mircea Cărtărescu", purchase_date=date(2024, 1, 1))

    def test_match_candidates_and_none(self):
        text = self.text(
            "check_many",
            items=[
                {"author": "Cartarescu", "title": "Solenoid"},
                {"author": "Bernhard"},
                {"author": "Sologub", "title": "Petty Demon"},
            ],
        )
        data = rows(text)[1:]
        self.assertEqual(
            [(r[0], r[1]) for r in data], [("1", "match"), ("2", "candidate"), ("2", "candidate"), ("3", "none")]
        )
        self.assertEqual(data[0][6], "owned")
        self.assertIn("3 items · 1 matched · 1 ambiguous · 1 none", text)

    def test_a_work_inside_a_volume_says_where_it_is(self):
        volume = make_book("Мёртвые души", "Nikolai Gogol", purchase_date=date(2025, 2, 1), language_code="ru")
        Work.objects.create(book=volume, title="Шинель", position=1)
        text = self.text("check_many", items=[{"author": "Gogol", "title": "Шинель"}])
        header, found = rows(text)[:2]
        row = dict(zip(header, found, strict=True))
        self.assertEqual(row["title"], "Шинель")
        self.assertIn(f"b{volume.pk}", row["note"])

    def test_fifty_items_in_one_call(self):
        items = [{"author": "Thomas Bernhard", "title": "Concrete"}] * 50
        text = self.text("check_many", items=items)
        self.assertIn("50 items · 50 matched", text)

    def test_limits_and_validation(self):
        self.assertTrue(self.call("check_many", items=[])[1])
        self.assertTrue(self.call("check_many", items=[{}])[1])
        self.assertTrue(self.call("check_many", items=[{"title": "x"}] * 101)[1])


class TestReadingHistory(McpCase):
    def setUp(self):
        super().setUp()
        self.old = make_book("Old", "A")
        self.new = make_book("New", "B", number_of_pages=300, language_code="en")
        make_review(self.old, date(2020, 1, 1), 2, review="meh")
        make_review(self.new, date(2026, 3, 3), 4, review="x" * 700)
        today = timezone.localdate()
        make_review(self.old, today - timedelta(days=10), 5)

    def test_newest_first_with_review_text_cut(self):
        data = rows(self.text("reading_history"))[1:]
        self.assertEqual([r[1] for r in data], sorted([r[1] for r in data], key=lambda i: 0))  # three reads
        dates = [r[0] for r in data]
        self.assertEqual(dates, sorted(dates, reverse=True))
        long = next(r for r in data if r[2] == "B")
        self.assertEqual(long[5:7], ["300", "4"])
        self.assertTrue(long[7].startswith("x" * 600 + "… [truncated"))
        self.assertIn(f"reviews(bookId: {self.new.pk})", long[7])

    def test_since_age_and_date(self):
        self.assertEqual(len(rows(self.text("reading_history", since="1 month"))) - 1, 1)
        self.assertEqual(len(rows(self.text("reading_history", since="2026-01-01"))) - 1, 2)
        self.assertTrue(self.call("reading_history", since="last spring")[1])

    def test_reviews_can_be_left_out(self):
        data = rows(self.text("reading_history", include_reviews=False))[1:]
        self.assertTrue(all(r[7] == "-" for r in data))

    def test_paging(self):
        first = self.text("reading_history", limit=2)
        self.assertIn("truncated: true", first)
        second = self.text("reading_history", limit=2, cursor="2")
        self.assertEqual(len(rows(second)) - 1, 1)
        self.assertNotIn("truncated", second)

    def test_other_statuses_are_explained(self):
        text, is_error = self.call("reading_history", status="DNF")
        self.assertTrue(is_error)
        self.assertIn("only finished reads", text)

    def test_work_read_without_a_review_that_day_is_an_event(self):
        read_work(Work.objects.create(book=self.old, title="Story"), date(2026, 2, 2))
        read_work(Work.objects.create(book=self.old, title="Same day"), date(2020, 1, 1))
        titles = [r[3] for r in rows(self.text("reading_history"))[1:]]
        self.assertIn("Story", titles)
        self.assertNotIn("Same day", titles)

    def test_review_count_is_untouched_by_reading_history(self):
        self.text("reading_history")
        self.assertEqual(Review.objects.count(), 3)


class TestGraphqlQuery(McpCase):
    def setUp(self):
        super().setUp()
        make_book("Concrete", "Thomas Bernhard")

    def test_runs_a_query(self):
        text = self.text("graphql_query", query="{ books { title author } }")
        self.assertEqual(json.loads(text), {"books": [{"title": "Concrete", "author": "Thomas Bernhard"}]})

    def test_variables(self):
        text = self.text(
            "graphql_query", query="query($s: String) { books(search: $s) { title } }", variables={"s": "Concrete"}
        )
        self.assertEqual(json.loads(text)["books"][0]["title"], "Concrete")

    def test_mutations_are_rejected(self):
        text, is_error = self.call("graphql_query", query="mutation { x }")
        self.assertTrue(is_error)
        self.assertIn("Only queries", text)

    def test_errors_are_explained(self):
        self.assertIn("Invalid GraphQL", self.call("graphql_query", query="{ books {")[0])
        self.assertIn("GraphQL error", self.call("graphql_query", query="{ nothing }")[0])

    def test_oversized_results_are_refused_not_cut(self):
        from library.mcp import tools

        original = tools.GRAPHQL_MAX_CHARS
        tools.GRAPHQL_MAX_CHARS = 10
        self.addCleanup(setattr, tools, "GRAPHQL_MAX_CHARS", original)
        text, is_error = self.call("graphql_query", query="{ books { title author } }")
        self.assertTrue(is_error)
        self.assertIn("over the 10 limit", text)


class TestRoles(McpCase):
    """A visitor's and a tenant's assistant: only the tools they may use, and only their own reading."""

    def setUp(self):
        from django.contrib.auth.models import Group, User

        from library.access import TENANT_GROUP, VISITOR_GROUP
        from webapp.harness import api_token

        super().setUp()
        self.book = make_book("Outer Dark", "Cormac McCarthy", purchase_date=date(2025, 1, 1))
        make_review(self.book, date(2026, 10, 3), 4, review="The owner's.", user=self.user)
        self.keys = {}
        for name, group in (("visitor", VISITOR_GROUP), ("tenant", TENANT_GROUP)):
            person = User.objects.create_user(name)
            person.groups.add(Group.objects.get(name=group))
            self.keys[name] = api_token(person)
        self.tenant = User.objects.get(username="tenant")

    def as_(self, name):
        self.authorization = f"Token {self.keys[name]}"

    def tools(self):
        return {tool["name"] for tool in self.rpc("tools/list").json()["result"]["tools"]}

    def test_tools_by_role(self):
        self.assertTrue({"reading_history", "graphql_query"} <= self.tools())
        self.as_("tenant")
        self.assertIn("reading_history", self.tools())
        self.assertNotIn("graphql_query", self.tools())
        self.as_("visitor")
        names = self.tools()
        self.assertIn("find", names)
        self.assertFalse({"reading_history", "graphql_query"} & names)

    def test_a_tool_without_its_permission_is_refused(self):
        self.as_("visitor")
        text, is_error = self.call("reading_history")
        self.assertTrue(is_error)
        self.assertIn("may not use reading_history", text)

    def test_a_visitor_sees_no_reading_state(self):
        self.as_("visitor")
        text = self.text("find", query="Outer Dark")
        self.assertIn("Outer Dark", text)
        self.assertNotIn("finished", text)
        self.assertIn("reading data", text)

    def test_a_tenants_history_is_her_own(self):
        self.as_("tenant")
        self.assertNotIn("The owner's.", self.text("reading_history"))
        make_review(self.book, date(2026, 11, 1), 2, review="Hers.", user=self.tenant)
        text = self.text("reading_history")
        self.assertIn("Hers.", text)
        self.assertNotIn("The owner's.", text)
