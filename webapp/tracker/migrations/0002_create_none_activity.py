from django.db import migrations


def create_none_activity(apps, schema_editor):
    Activity = apps.get_model("tracker", "Activity")
    Activity.objects.get_or_create(name="None")


def delete_none_activity(apps, schema_editor):
    Activity = apps.get_model("tracker", "Activity")
    Activity.objects.filter(name="None").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("tracker", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(create_none_activity, delete_none_activity),
    ]
