"""The dictionary user as a group (`dictionary/access.py` says what it may do); assign it in the admin."""

from django.contrib.auth.management import create_permissions
from django.contrib.contenttypes.management import create_contenttypes
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

# A copy, not an import of dictionary.access: a migration keeps what it did when the code changes.
GROUPS = {"Dictionary user": ("open_dictionary", "add_machinetranslation")}


def create_groups(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    # permissions are otherwise made after all migrations; the stub app config needs `models_module` for that
    config = apps.get_app_config("dictionary")
    config.models_module = True  # type: ignore[assignment]  # create_permissions only checks it is set
    create_contenttypes(config, apps=apps, verbosity=0)
    create_permissions(config, apps=apps, verbosity=0)
    config.models_module = None
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for name, codenames in GROUPS.items():
        group, _ = Group.objects.get_or_create(name=name)
        group.permissions.set(Permission.objects.filter(content_type__app_label="dictionary", codename__in=codenames))


def delete_groups(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    apps.get_model("auth", "Group").objects.filter(name__in=GROUPS).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("dictionary", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(create_groups, delete_groups)]
