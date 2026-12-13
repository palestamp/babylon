"""The two library roles as groups (`library/access.py` says what each may do); assign one in the admin."""

from django.contrib.auth.management import create_permissions
from django.contrib.contenttypes.management import create_contenttypes
from django.db import migrations

# A copy, not an import of library.access: a migration keeps what it did when the code changes.
GROUPS = {
    "Library visitor": ("open_library",),
    "Library tenant": ("open_library", "add_book", "change_book", "add_work", "change_work", "keep_reading"),
}


def create_groups(apps, schema_editor):
    # permissions are otherwise made after all migrations; the stub app config needs `models_module` for that
    config = apps.get_app_config("library")
    config.models_module = True
    create_contenttypes(config, apps=apps, verbosity=0)
    create_permissions(config, apps=apps, verbosity=0)
    config.models_module = None
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for name, codenames in GROUPS.items():
        group, _ = Group.objects.get_or_create(name=name)
        group.permissions.set(Permission.objects.filter(content_type__app_label="library", codename__in=codenames))


def delete_groups(apps, schema_editor):
    apps.get_model("auth", "Group").objects.filter(name__in=GROUPS).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("library", "0035_per_person_reading"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(create_groups, delete_groups)]
