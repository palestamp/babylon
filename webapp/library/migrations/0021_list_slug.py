from django.db import migrations, models
from django.utils.text import slugify


def backfill_slugs(apps, schema_editor):
    List = apps.get_model("library", "List")
    taken: set[str] = set()
    for list_ in List.objects.order_by("id"):
        base = slugify(list_.name) or "list"
        candidate, n = base, 1
        while candidate in taken:
            n += 1
            candidate = f"{base}-{n}"
        taken.add(candidate)
        list_.slug = candidate
        list_.save(update_fields=["slug"])


class Migration(migrations.Migration):

    dependencies = [
        ("library", "0020_list_ordering"),
    ]

    operations = [
        migrations.AddField(
            model_name="list",
            name="slug",
            field=models.SlugField(default="", editable=False, max_length=500),
            preserve_default=False,
        ),
        migrations.RunPython(backfill_slugs, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="list",
            name="slug",
            field=models.SlugField(editable=False, max_length=500, unique=True),
        ),
    ]
