"""Reviews, work reads and lists become each person's own; list names leave the text index.

Existing rows go to the first superuser (else the first user): the library's owner until now. A work ticked read
becomes a `WorkRead` of that person. `book_fts` is rebuilt without its `lists` column (`@list` searches one's own
lists instead); the triggers are dropped first, because SQLite rebuilds the work and list tables here."""

from importlib import import_module

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

OLD = import_module("library.migrations.0028_book_fts")

TRIGGERS = [
    "book_fts_book_insert",
    "book_fts_book_update",
    "book_fts_book_delete",
    "book_fts_work_insert",
    "book_fts_work_update",
    "book_fts_work_delete",
]


def reindex_sql(ids):
    fold = OLD.fold
    return f"""
        DELETE FROM book_fts WHERE rowid IN ({ids});
        INSERT INTO book_fts(rowid, title, author, works, publisher, isbn, description, description_folded)
        SELECT b.id, {fold("b.title")}, {fold("b.author")},
               {fold("(SELECT group_concat(w.title, ' ') FROM library_work w WHERE w.book_id = b.id)")},
               b.publisher, b.isbn, b.description, {fold("b.description")}
        FROM library_book b WHERE b.id IN ({ids});
    """


def create_sql():
    def trigger(name, event, table, body):
        return f"CREATE TRIGGER {name} AFTER {event} ON {table} BEGIN {body} END"

    return [
        """
        CREATE VIRTUAL TABLE book_fts USING fts5(
            title, author, works, publisher, isbn, description, description_folded,
            tokenize='unicode61 remove_diacritics 2', prefix='2 3'
        )
        """,
        trigger("book_fts_book_insert", "INSERT", "library_book", reindex_sql("SELECT NEW.id")),
        trigger(
            "book_fts_book_update",
            "UPDATE OF title, author, publisher, isbn, description",
            "library_book",
            reindex_sql("SELECT NEW.id"),
        ),
        trigger("book_fts_book_delete", "DELETE", "library_book", "DELETE FROM book_fts WHERE rowid = OLD.id;"),
        trigger("book_fts_work_insert", "INSERT", "library_work", reindex_sql("SELECT NEW.book_id")),
        trigger(
            "book_fts_work_update",
            "UPDATE OF title, book_id",
            "library_work",
            reindex_sql("SELECT NEW.book_id UNION SELECT OLD.book_id"),
        ),
        trigger("book_fts_work_delete", "DELETE", "library_work", reindex_sql("SELECT OLD.book_id")),
    ]


def drop_old_index(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for statement in OLD.drop_sql():
            cursor.execute(statement)


def create_old_index(apps, schema_editor):
    OLD.create(apps, schema_editor)


def create_index(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        statements = create_sql()
        cursor.execute(statements[0])
        cursor.execute(reindex_sql("SELECT id FROM library_book").split(";")[1])
        for statement in statements[1:]:
            cursor.execute(statement)


def drop_index(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for name in TRIGGERS:
            cursor.execute(f"DROP TRIGGER IF EXISTS {name}")
        cursor.execute("DROP TABLE IF EXISTS book_fts")


def give_to_the_owner(apps, schema_editor):
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    Review = apps.get_model("library", "Review")
    List = apps.get_model("library", "List")
    Work = apps.get_model("library", "Work")
    WorkRead = apps.get_model("library", "WorkRead")
    read = Work.objects.filter(read=True)
    if not (Review.objects.exists() or List.objects.exists() or read.exists()):
        return
    owner = User.objects.filter(is_superuser=True).order_by("pk").first() or User.objects.order_by("pk").first()
    if owner is None:
        raise RuntimeError("The library has reviews, lists or read works but there is no user to give them to.")
    Review.objects.update(user=owner)
    List.objects.update(user=owner)
    WorkRead.objects.bulk_create(
        WorkRead(user=owner, work_id=pk, date_read=date_read) for pk, date_read in read.values_list("pk", "date_read")
    )


def back_to_the_work(apps, schema_editor):
    Work = apps.get_model("library", "Work")
    WorkRead = apps.get_model("library", "WorkRead")
    for work_id, date_read in WorkRead.objects.values_list("work_id", "date_read"):
        Work.objects.filter(pk=work_id).update(read=True, date_read=date_read)


class Migration(migrations.Migration):
    dependencies = [
        ("library", "0034_open_permission"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(drop_old_index, create_old_index),
        migrations.AddField(
            model_name="review",
            name="user",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="reviews",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="list",
            name="user",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="book_lists",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.CreateModel(
            name="WorkRead",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date_read", models.DateField(blank=True, null=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="work_reads",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "work",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="reads", to="library.work"
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("user", "work"), name="library_one_read_per_work_and_user")
                ],
            },
        ),
        migrations.RunPython(give_to_the_owner, back_to_the_work),
        migrations.AlterField(
            model_name="review",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE, related_name="reviews", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AlterField(
            model_name="list",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE, related_name="book_lists", to=settings.AUTH_USER_MODEL
            ),
        ),
        migrations.AlterField(
            model_name="list",
            name="slug",
            field=models.SlugField(editable=False, max_length=500),
        ),
        migrations.AddConstraint(
            model_name="list",
            constraint=models.UniqueConstraint(fields=("user", "slug"), name="library_list_slug_per_user"),
        ),
        migrations.RemoveField(model_name="work", name="read"),
        migrations.RemoveField(model_name="work", name="date_read"),
        migrations.AlterModelOptions(
            name="review",
            options={
                "ordering": ["-date_read"],
                "permissions": [("keep_reading", "Can keep their own reviews, reads and lists")],
            },
        ),
        migrations.AlterModelOptions(
            name="book",
            options={
                "permissions": [
                    ("open_library", "Can open the library"),
                    ("view_library_stats", "Can see the library's cost and count stats"),
                    ("use_library_api", "Can use the library's GraphQL API"),
                ]
            },
        ),
        migrations.RunPython(create_index, drop_index),
    ]
