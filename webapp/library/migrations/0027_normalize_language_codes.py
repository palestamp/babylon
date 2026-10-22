from django.db import migrations

# Stray values from imports; anything else is left alone.
LANGUAGE_CODES = {
    "ру": "ru",
    "dutch; flemish": "nl",
    "portuguese": "pt",
}


def normalize_language_codes(apps, schema_editor):
    Book = apps.get_model("library", "Book")
    for book in Book.objects.exclude(language_code__isnull=True).exclude(language_code=""):
        value = book.language_code.strip().lower()
        value = LANGUAGE_CODES.get(value, value)
        if value != book.language_code:
            Book.objects.filter(pk=book.pk).update(language_code=value)


class Migration(migrations.Migration):
    dependencies = [
        ("library", "0026_work_position"),
    ]

    operations = [
        migrations.RunPython(normalize_language_codes, migrations.RunPython.noop),
    ]
