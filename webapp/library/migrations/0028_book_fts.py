from django.db import migrations

TRIGGERS = [
    "book_fts_book_insert",
    "book_fts_book_update",
    "book_fts_book_delete",
    "book_fts_work_insert",
    "book_fts_work_update",
    "book_fts_work_delete",
    "book_fts_assignment_insert",
    "book_fts_assignment_delete",
    "book_fts_list_rename",
]


def fold(column: str) -> str:
    """`ё` is not folded into `е` by the tokenizer's diacritics removal"""
    return f"replace(replace({column}, 'ё', 'е'), 'Ё', 'Е')"


def reindex_sql(ids: str) -> str:
    """Rebuild the index rows of the books whose ids `ids` (a SELECT) returns.

    The `WHERE b.id IN` guard on the insert keeps a book that is being deleted out of the index.
    `description` keeps the text as written, for snippets; `description_folded` is what the search matches.
    """
    return f"""
        DELETE FROM book_fts WHERE rowid IN ({ids});
        INSERT INTO book_fts(rowid, title, author, works, lists, publisher, isbn, description, description_folded)
        SELECT b.id, {fold("b.title")}, {fold("b.author")},
               {fold("(SELECT group_concat(w.title, ' ') FROM library_work w WHERE w.book_id = b.id)")},
               {fold("(SELECT group_concat(l.name, ' ') FROM library_listassignment a JOIN library_list l ON l.id = a.list_id WHERE a.book_id = b.id)")},
               b.publisher, b.isbn, b.description, {fold("b.description")}
        FROM library_book b WHERE b.id IN ({ids});
    """


def create_sql():
    statements = [
        """
        CREATE VIRTUAL TABLE book_fts USING fts5(
            title, author, works, lists, publisher, isbn, description, description_folded,
            tokenize='unicode61 remove_diacritics 2', prefix='2 3'
        )
        """,
    ]

    def trigger(name, event, table, body):
        return f"CREATE TRIGGER {name} AFTER {event} ON {table} BEGIN {body} END"

    statements += [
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
        trigger("book_fts_assignment_insert", "INSERT", "library_listassignment", reindex_sql("SELECT NEW.book_id")),
        trigger("book_fts_assignment_delete", "DELETE", "library_listassignment", reindex_sql("SELECT OLD.book_id")),
        trigger(
            "book_fts_list_rename",
            "UPDATE OF name",
            "library_list",
            reindex_sql("SELECT book_id FROM library_listassignment WHERE list_id = NEW.id"),
        ),
    ]
    return statements


def drop_sql():
    return [f"DROP TRIGGER IF EXISTS {name}" for name in TRIGGERS] + ["DROP TABLE IF EXISTS book_fts"]


def create(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(create_sql()[0])
        # sqlite3 runs one statement per execute(); backfill = delete (nothing yet) + insert
        cursor.execute(reindex_sql("SELECT id FROM library_book").split(";")[1])
        for statement in create_sql()[1:]:
            cursor.execute(statement)


def drop(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for statement in drop_sql():
            cursor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [
        ("library", "0027_normalize_language_codes"),
    ]

    operations = [migrations.RunPython(create, drop)]
