"""The training tenant: her own plan and log, and she adds exercises but never changes the shared catalogue."""

from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase
from django.urls import reverse

from training.access import GROUPS, TENANT_GROUP
from training.models import Exercise
from training.services import planning


class TenantTests(TestCase):
    def setUp(self) -> None:
        self.tenant = User.objects.create_user("tenant", password="pw")
        self.tenant.groups.add(Group.objects.get(name=TENANT_GROUP))
        self.client.force_login(self.tenant)
        self.squat = Exercise.objects.create(name="Squat")

    def test_the_group_holds_exactly_its_permissions(self) -> None:
        group = Group.objects.get(name=TENANT_GROUP)
        self.assertEqual(
            set(group.permissions.values_list("content_type__app_label", "codename")),
            {("training", codename) for codename in GROUPS[TENANT_GROUP]},
        )

    def test_she_opens_her_pages(self) -> None:
        for name in (
            "home",
            "plan",
            "exercises",
            "exercise_new",
            "muscles",
            "meals",
            "measurements",
            "measurements_new",
            "stats",
        ):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(f"training:{name}")).status_code, 200)

    def test_she_adds_exercises(self) -> None:
        self.client.post(reverse("training:exercise_new"), {"name": "Deadlift", "load": "total"})
        program = planning.create_program(self.tenant, "Mine")
        workout = planning.add_workout(program, "A")
        self.client.post(reverse("training:planned_add", args=[workout.pk]), {"name": "Pull-up", "kind": "bodyweight"})
        self.assertEqual(set(Exercise.objects.values_list("name", flat=True)), {"Squat", "Deadlift", "Pull-up"})

    def test_she_cannot_bring_back_an_archived_exercise_by_naming_it(self) -> None:
        self.squat.archived = True
        self.squat.save()
        workout = planning.add_workout(planning.create_program(self.tenant, "Mine"), "A")

        self.client.post(reverse("training:planned_add", args=[workout.pk]), {"name": "squat", "kind": "weighted"})

        self.squat.refresh_from_db()
        self.assertTrue(self.squat.archived)
        self.assertFalse(workout.exercises.exists())

    def test_she_never_changes_the_shared_catalogue(self) -> None:
        pk = self.squat.pk
        for name, args, data in [
            ("exercise_edit", [pk], {"name": "Mine now", "kind": "weighted"}),
            ("exercise_muscles", [pk], {"muscle_quads": "primary"}),
            ("exercise_muscles_fill", [], {}),
            ("exercise_archive", [pk], {"archived": "1"}),
            ("exercise_delete", [pk], {}),
        ]:
            with self.subTest(view=name):
                self.assertEqual(self.client.post(reverse(f"training:{name}", args=args), data).status_code, 403)
        self.squat.refresh_from_db()
        self.assertEqual((self.squat.name, self.squat.archived), ("Squat", False))
        self.assertFalse(self.squat.muscles.exists())

    def test_she_is_refused_the_editors(self) -> None:
        for name in ("exercise_edit", "exercise_muscles"):
            with self.subTest(view=name):
                self.assertEqual(self.client.get(reverse(f"training:{name}", args=[self.squat.pk])).status_code, 403)

    def test_her_catalogue_page_offers_adding_only(self) -> None:
        html = self.client.get(reverse("training:exercises")).content.decode()
        self.assertIn(reverse("training:exercise_new"), html)
        for hidden in (
            reverse("training:exercise_edit", args=[self.squat.pk]),
            reverse("training:exercise_muscles", args=[self.squat.pk]),
            "training-muscle-chip",
            "rename or change kind",
            "archive",
            reverse("training:exercise_delete", args=[1]),
        ):
            self.assertNotIn(hidden, html)


class NoAddingTests(TestCase):
    def test_without_adding_the_page_and_its_link_are_away(self) -> None:
        user = User.objects.create_user("reader", password="pw")
        user.user_permissions.add(Permission.objects.get(codename="open_training"))
        self.client.force_login(user)
        url = reverse("training:exercise_new")

        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {"name": "Lunge", "load": "total"}).status_code, 403)
        self.assertNotContains(self.client.get(reverse("training:exercises")), url)
        self.assertFalse(Exercise.objects.exists())

    def test_without_adding_a_new_name_is_refused(self) -> None:
        from training.services.common import TrainingError

        with self.assertRaisesMessage(TrainingError, "may not add one"):
            planning.find_or_create_exercise("Lunge", "weighted", may_create=False)
        Exercise.objects.create(name="Lunge")
        self.assertEqual(planning.find_or_create_exercise("lunge", "weighted", may_create=False).name, "Lunge")

    def test_without_changing_an_archived_one_is_refused(self) -> None:
        from training.services.common import TrainingError

        Exercise.objects.create(name="Lunge", archived=True)
        with self.assertRaisesMessage(TrainingError, "Lunge is archived"):
            planning.find_or_create_exercise("lunge", "weighted", may_restore=False)
        self.assertTrue(Exercise.objects.get(name="Lunge").archived)
