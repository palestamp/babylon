"""Each person's own plan and log: a program and a session belong to a user. What was logged before was one
person's, the owner's: the first superuser (or, without one, the first user) gets it all."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.db.models import Q


def assign_owner(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    Program = apps.get_model("training", "Program")
    WorkoutSession = apps.get_model("training", "WorkoutSession")
    if not Program.objects.exists() and not WorkoutSession.objects.exists():
        return
    User = apps.get_model(settings.AUTH_USER_MODEL)
    owner = User.objects.filter(is_superuser=True).order_by("pk").first() or User.objects.order_by("pk").first()
    if owner is None:
        raise RuntimeError("Training data exists but no user to own it: create a superuser, then migrate again.")
    Program.objects.update(user=owner)
    WorkoutSession.objects.update(user=owner)


class Migration(migrations.Migration):

    dependencies = [
        ("training", "0003_muscles_and_effort"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="program",
            name="user",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="training_programs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="workoutsession",
            name="user",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="training_sessions",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RunPython(assign_owner, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="program",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="training_programs",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="workoutsession",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="training_sessions",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="program",
            name="training_one_active_program",
        ),
        migrations.AddConstraint(
            model_name="program",
            constraint=models.UniqueConstraint(
                condition=Q(active=True), fields=("user",), name="training_one_active_program_per_user"
            ),
        ),
        migrations.AddConstraint(
            model_name="workoutsession",
            constraint=models.UniqueConstraint(
                condition=Q(finished_at__isnull=True), fields=("user",), name="training_one_open_session_per_user"
            ),
        ),
    ]
