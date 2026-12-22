"""Words live in their dictionary's database, what people keep in the main one, and nothing else goes there."""

from django.contrib.auth.models import User
from django.db import router
from django.test import SimpleTestCase

from lexicon.models import Entry, Form, SavedWord

from .sources import DATABASE


class RoutingTests(SimpleTestCase):
    def test_related_rows_follow_the_entry_they_came_from(self) -> None:
        entry = Entry(lemma="huis", pos="noun")
        entry._state.db = DATABASE
        self.assertEqual(router.db_for_read(Form, instance=entry), DATABASE)
        self.assertEqual(router.db_for_read(SavedWord), "default")

    def test_migrations(self) -> None:
        self.assertTrue(router.allow_migrate(DATABASE, "lexicon", model_name="entry"))
        self.assertFalse(router.allow_migrate("default", "lexicon", model_name="entry"))
        self.assertTrue(router.allow_migrate("default", "lexicon", model_name="savedword"))
        self.assertFalse(router.allow_migrate(DATABASE, "lexicon", model_name="savedword"))
        self.assertFalse(router.allow_migrate(DATABASE, "lexicon"))  # the roles' data migration
        self.assertTrue(router.allow_migrate(DATABASE, "lexicon", words=True))  # SQL for the words' databases
        self.assertFalse(router.allow_migrate("default", "lexicon", words=True))
        self.assertFalse(router.allow_migrate(DATABASE, "auth", model_name="user"))
        self.assertTrue(router.allow_migrate("default", "auth", model_name="user"))

    def test_no_relation_crosses_the_databases(self) -> None:
        self.assertFalse(router.allow_relation(Entry(), User()))
        self.assertTrue(router.allow_relation(SavedWord(), User()))
        self.assertTrue(router.allow_relation(Entry(), Form()))
