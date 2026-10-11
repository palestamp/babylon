from django.db import migrations


def delete_content_types(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    ContentType.objects.filter(app_label__in=["scraper", "tracker"]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("library", "0022_tags_to_lists"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            DROP TABLE IF EXISTS tracker_logrecord;
            DROP TABLE IF EXISTS tracker_activity;
            DROP TABLE IF EXISTS scraper_founditem;
            DROP TABLE IF EXISTS scraper_savedsearch;
            DELETE FROM django_migrations WHERE app IN ('scraper', 'tracker');
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
        migrations.RunPython(delete_content_types, migrations.RunPython.noop),
    ]
