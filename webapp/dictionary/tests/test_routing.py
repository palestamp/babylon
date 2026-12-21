"""The words live in the dictionary database, what people keep in the main one, and nothing else goes there."""

from django.contrib.auth.models import User
from django.db import router
from django.test import SimpleTestCase

from dictionary.models import Entry, Form, SavedWord
from dictionary.routers import DATABASE


class RoutingTests(SimpleTestCase):
    def test_reads_and_writes(self) -> None:
        self.assertEqual(router.db_for_read(Entry), DATABASE)
        self.assertEqual(router.db_for_write(Form), DATABASE)
        self.assertEqual(router.db_for_read(SavedWord), "default")

    def test_migrations(self) -> None:
        self.assertTrue(router.allow_migrate(DATABASE, "dictionary", model_name="entry"))
        self.assertFalse(router.allow_migrate("default", "dictionary", model_name="entry"))
        self.assertTrue(router.allow_migrate("default", "dictionary", model_name="savedword"))
        self.assertFalse(router.allow_migrate(DATABASE, "dictionary", model_name="savedword"))
        self.assertFalse(router.allow_migrate(DATABASE, "dictionary"))  # the roles' data migration
        self.assertFalse(router.allow_migrate(DATABASE, "auth", model_name="user"))
        self.assertTrue(router.allow_migrate("default", "auth", model_name="user"))

    def test_no_relation_crosses_the_databases(self) -> None:
        self.assertFalse(router.allow_relation(Entry(), User()))
        self.assertTrue(router.allow_relation(SavedWord(), User()))
        self.assertTrue(router.allow_relation(Entry(), Form()))
