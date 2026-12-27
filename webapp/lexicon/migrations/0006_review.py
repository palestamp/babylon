"""Reviews of saved words. The words saved before there were any are spread over the coming days, the oldest first,
so they don't all come up at once."""

from datetime import timedelta

import django.db.models.deletion
import lexicon.models
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.utils import timezone

PER_DAY = 10  # of one person's words of one dictionary


def spread(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    SavedWord = apps.get_model("lexicon", "SavedWord")
    database = schema_editor.connection.alias
    tomorrow = timezone.localdate() + timedelta(days=1)
    counted: dict[tuple[int, str], int] = {}
    words = list(SavedWord.objects.using(database).order_by("created_at", "id"))
    for word in words:
        volume = (word.user_id, word.dictionary)
        word.due_on = tomorrow + timedelta(days=counted.get(volume, 0) // PER_DAY)
        counted[volume] = counted.get(volume, 0) + 1
    SavedWord.objects.using(database).bulk_update(words, ["due_on"], batch_size=500)


class Migration(migrations.Migration):

    dependencies = [
        ('lexicon', '0005_webster_notes'),
    ]

    operations = [
        migrations.AddField(
            model_name='savedword',
            name='difficulty',
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='savedword',
            name='due_on',
            field=models.DateField(default=lexicon.models.tomorrow),
        ),
        migrations.AddField(
            model_name='savedword',
            name='reviewed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='savedword',
            name='stability',
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='Review',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('answered_at', models.DateTimeField()),
                ('knew', models.BooleanField()),
                ('word', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reviews', to='lexicon.savedword')),
            ],
            options={
                'ordering': ['id'],
                'default_permissions': (),
            },
        ),
        migrations.RunPython(spread, migrations.RunPython.noop),
    ]
