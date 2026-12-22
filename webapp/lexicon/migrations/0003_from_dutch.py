"""The app was called `dutch`. What people kept moves into Lexicon's tables, who could open Dutch can open Lexicon, and
the old tables go: in the main database those of saved words, lookups and Google's translations; in the Dutch
dictionary's own, the words (`import_lexicon dutch` builds them again).

Raw SQL for the old tables, since the app that had their models is gone. Every step does nothing where there is nothing
to move (a new installation)."""

from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

# old table -> (new table, the columns carried over)
PERSONAL = {
    "dutch_savedword": ("lexicon_savedword", ("user_id", "lemma", "pos", "note", "created_at")),
    "dutch_lookup": ("lexicon_lookup", ("user_id", "lemma", "pos", "looked_up_at")),
    "dutch_machinetranslation": ("lexicon_machinetranslation", ("lemma", "pos", "lang", "text", "created_at")),
}
WORDS = ("dutch_term", "dutch_example", "dutch_gloss", "dutch_form", "dutch_entry")  # children before entries
PERMISSIONS = {"open_dutch": "open_lexicon", "add_machinetranslation": "add_machinetranslation"}  # old -> new
OLD_GROUP, NEW_GROUP = "Dutch user", "Lexicon user"


def move_rows(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    connection = schema_editor.connection
    with connection.cursor() as cursor:
        present = set(connection.introspection.table_names(cursor))
        for old, (new, columns) in PERSONAL.items():
            if old not in present:
                continue
            have = {column.name for column in connection.introspection.get_table_description(cursor, old)}
            # before `dutch.0003` a lookup held the text typed, which names no word: nothing to carry over
            if set(columns) <= have:
                names = ", ".join(columns)
                cursor.execute(f"INSERT INTO {new} (dictionary, {names}) SELECT 'dutch', {names} FROM {old}")
                cursor.execute(f"SELECT (SELECT COUNT(*) FROM {old}), (SELECT COUNT(*) FROM {new})")
                before, after = cursor.fetchone()
                if before != after:
                    raise RuntimeError(f"{old}: {before} rows, {after} in {new}; nothing was changed")
            # left behind, its foreign key to the user would block deleting one
            cursor.execute(f"DROP TABLE {old}")


def move_access(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    ContentType = apps.get_model("contenttypes", "ContentType")
    new = {p.codename: p for p in Permission.objects.filter(content_type__app_label="lexicon")}
    for old in Permission.objects.filter(content_type__app_label="dutch", codename__in=PERMISSIONS):
        target = new[PERMISSIONS[old.codename]]
        for group in old.group_set.exclude(name=OLD_GROUP):
            group.permissions.add(target)
        for user in old.user_set.all():
            user.user_permissions.add(target)
    old_group = Group.objects.filter(name=OLD_GROUP).first()
    if old_group:
        group = Group.objects.get(name=NEW_GROUP)
        group.permissions.add(*old_group.permissions.exclude(content_type__app_label="dutch"))
        for user in old_group.user_set.all():
            user.groups.add(group)
        old_group.delete()
    ContentType.objects.filter(app_label="dutch").delete()  # and with them the old permissions


class Migration(migrations.Migration):
    dependencies = [
        ("lexicon", "0002_roles"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(move_rows, migrations.RunPython.noop),
        migrations.RunPython(move_access, migrations.RunPython.noop),
        migrations.RunSQL(
            [f"DROP TABLE IF EXISTS {table}" for table in WORDS], migrations.RunSQL.noop, hints={"words": True}
        ),
    ]
