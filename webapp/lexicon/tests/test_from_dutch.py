"""The move from the `dutch` app (migration `0003_from_dutch`): what people kept, and who could open it. The old tables
are made here as Django made them, since the app that had their models is gone."""

from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import TestCase

from lexicon.models import Lookup, MachineTranslation, SavedWord

migration = import_module("lexicon.migrations.0003_from_dutch")

_USER = '"user_id" integer NOT NULL REFERENCES "auth_user" ("id") DEFERRABLE INITIALLY DEFERRED'
_ID = '"id" integer NOT NULL PRIMARY KEY AUTOINCREMENT'
SAVED = f'CREATE TABLE "dutch_savedword" ({_ID}, "lemma" text, "pos" text, "note" text, "created_at" datetime, {_USER})'
LOOKUP = f'CREATE TABLE "dutch_lookup" ({_ID}, "lemma" text, "pos" text, "looked_up_at" datetime, {_USER})'
# as before `dutch.0003`: the text typed, no word
LOOKUP_TEXT = f'CREATE TABLE "dutch_lookup" ({_ID}, "query" text, "looked_up_at" datetime, {_USER})'
TRANSLATION = (
    f'CREATE TABLE "dutch_machinetranslation" ({_ID}, "lemma" text, "pos" text, "lang" text, "text" text,'
    ' "created_at" datetime)'
)
# what later migrations added to the saved words' table: not there yet when the move runs
LATER = ("due_on", "stability", "difficulty", "reviewed_at", "paused", "sense_text", "sense_labels", "sense_source")


def run(*statements: str) -> None:
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def tables() -> set[str]:
    with connection.cursor() as cursor:
        return set(connection.introspection.table_names(cursor))


def move() -> None:
    editor = mock.Mock(connection=connection)
    migration.move_rows(apps, editor)
    migration.move_access(apps, editor)


def old_permission(model: str, codename: str) -> Permission:
    content_type, _ = ContentType.objects.get_or_create(app_label="dutch", model=model)
    return Permission.objects.create(content_type=content_type, codename=codename, name=codename)


class RowTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user("reader")

    def test_what_people_kept_moves_to_the_dutch_dictionary(self) -> None:
        run(
            *(f"ALTER TABLE lexicon_savedword DROP COLUMN {column}" for column in LATER),  # undone with the test
            SAVED,
            LOOKUP,
            TRANSLATION,
            f"INSERT INTO dutch_savedword VALUES (7, 'huis', 'noun', 'a song', '2026-12-20 10:00:00', {self.user.pk})",
            f"INSERT INTO dutch_lookup VALUES (3, 'lopen', 'verb', '2026-12-21 09:00:00', {self.user.pk})",
            "INSERT INTO dutch_machinetranslation VALUES (1, 'tuinhuis', 'noun', 'ru', 'домик', '2026-12-21 09:00:00')",
        )

        move()

        saved = SavedWord.objects.defer(*LATER).get()
        self.assertEqual((saved.dictionary, saved.lemma, saved.pos, saved.note), ("dutch", "huis", "noun", "a song"))
        self.assertEqual((saved.user, saved.created_at.isoformat()), (self.user, "2026-12-20T10:00:00+00:00"))
        lookup = Lookup.objects.get()
        self.assertEqual((lookup.dictionary, lookup.lemma, lookup.user), ("dutch", "lopen", self.user))
        self.assertEqual(MachineTranslation.objects.get(dictionary="dutch").text, "домик")
        self.assertFalse({name for name in tables() if name.startswith("dutch_")})
        self.user.delete()  # nothing left behind holds a key to the user

    def test_lookups_of_typed_text_are_dropped(self) -> None:
        run(LOOKUP_TEXT, f"INSERT INTO dutch_lookup VALUES (1, 'hui', '2026-12-21 09:00:00', {self.user.pk})")

        move()

        self.assertFalse(Lookup.objects.exists())
        self.assertNotIn("dutch_lookup", tables())

    def test_a_new_installation_has_nothing_to_move(self) -> None:
        groups = set(Group.objects.values_list("name", flat=True))

        move()

        self.assertFalse(SavedWord.objects.exists())
        self.assertEqual(set(Group.objects.values_list("name", flat=True)), groups)


class AccessTests(TestCase):
    def test_whoever_could_open_dutch_opens_lexicon(self) -> None:
        opens = old_permission("savedword", "open_dutch")
        asks = old_permission("machinetranslation", "add_machinetranslation")
        other = Permission.objects.get(codename="open_library")
        dutch_users = Group.objects.create(name="Dutch user")
        dutch_users.permissions.add(opens, asks, other)
        family = Group.objects.create(name="Family")
        family.permissions.add(opens)
        member, relative, direct = (User.objects.create_user(name) for name in ("member", "relative", "direct"))
        member.groups.add(dutch_users)
        relative.groups.add(family)
        direct.user_permissions.add(opens)

        move()

        for user in (member, relative, direct):
            with self.subTest(user=user.username):
                self.assertTrue(User.objects.get(pk=user.pk).has_perm("lexicon.open_lexicon"))
        member = User.objects.get(pk=member.pk)
        self.assertTrue(member.has_perm("lexicon.add_machinetranslation"))
        self.assertTrue(member.has_perm("library.open_library"))  # what else the group gave
        self.assertEqual(list(member.groups.values_list("name", flat=True)), ["Lexicon user"])
        self.assertFalse(User.objects.get(pk=direct.pk).has_perm("lexicon.add_machinetranslation"))
        self.assertFalse(Group.objects.filter(name="Dutch user").exists())
        self.assertFalse(ContentType.objects.filter(app_label="dutch").exists())
