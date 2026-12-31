"""Training's MCP tools, called like the claude.ai connector calls them: each person builds only their own plan, and
the shared catalogue is only ever added to."""

from typing import Any

from django.contrib.auth.models import Group, User
from oauth2_provider.models import AccessToken

from training.access import TENANT_GROUP
from training.models import Exercise, ExerciseMuscle, PlannedExercise, PlannedSet, Program, Workout
from webapp.harness import McpCase, api_token

from .factories import WARMUP_10, WORK_6_8, day, lifter, make_exercise, make_program, make_workout, train

WRITE_TOOLS = {
    "training_add_program",
    "training_update_program",
    "training_delete_program",
    "training_add_workout",
    "training_update_workout",
    "training_delete_workout",
    "training_add_planned_exercise",
    "training_update_planned_exercise",
    "training_remove_planned_exercise",
    "training_add_exercise",
}


def rows(text: str) -> list[list[str]]:
    """The tab-separated lines of a tool result (header first, footer lines dropped)."""
    return [line.split("\t") for line in text.splitlines() if "\t" in line]


class TrainingToolCase(McpCase):
    """Calls as `lifter` (training and the whole catalogue, not a superuser), with both training scopes."""

    def setUp(self) -> None:
        self.as_user(lifter())
        self.bench = make_exercise("Bench press")
        self.row = make_exercise("Barbell row")
        self.program = make_program()
        self.upper = make_workout(self.program, "Upper A", [(self.bench, [WARMUP_10, WORK_6_8, WORK_6_8])])
        self.lower = make_workout(self.program, "Lower A")

    def as_user(self, user: User, *scopes: str) -> None:
        AccessToken.objects.all().delete()  # `grant` makes the one token again, for `user`
        self.user = user
        self.key = api_token(user)
        self.grant(*(scopes or ("training:read", "training:write")))

    def names(self) -> set[str]:
        return {tool["name"] for tool in self.rpc("tools/list").json()["result"]["tools"]}

    def planned(self, workout: Workout) -> list[tuple[str, list[tuple[str, int, int]]]]:
        """(exercise, [(type, min, max)]) of each planned exercise of `workout`, in order."""
        return [
            (
                item.exercise.name,
                [(s.type, s.reps_min, s.reps_max) for s in PlannedSet.objects.filter(planned_exercise=item)],
            )
            for item in workout.exercises.order_by("position")
        ]


class AccessTests(TrainingToolCase):
    def test_an_api_token_reads_but_cannot_write(self) -> None:
        self.authorization = f"Token {self.key}"

        self.assertLessEqual({"training_plan", "training_exercises"}, self.names())
        self.assertFalse(WRITE_TOOLS & self.names())
        text, is_error = self.call("training_add_program", name="Mine")
        self.assertTrue(is_error)
        self.assertIn("training:write", text)

    def test_the_write_tools_say_what_they_do(self) -> None:
        tools = {t["name"]: t for t in self.rpc("tools/list").json()["result"]["tools"]}

        self.assertEqual(WRITE_TOOLS, {name for name, tool in tools.items() if not tool["annotations"]["readOnlyHint"]})
        destructive = {name for name, tool in tools.items() if tool["annotations"]["destructiveHint"]}
        self.assertEqual(
            destructive, {"training_delete_program", "training_delete_workout", "training_remove_planned_exercise"}
        )

    def test_none_changes_or_deletes_a_catalogue_exercise(self) -> None:
        self.assertFalse(
            {name for name in self.names() if "exercise" in name}
            - {
                "training_exercises",
                "training_add_exercise",
                "training_add_planned_exercise",
                "training_update_planned_exercise",
                "training_remove_planned_exercise",
            }
        )

    def test_the_schemas_come_from_the_pages_forms(self) -> None:
        tools = {t["name"]: t["inputSchema"] for t in self.rpc("tools/list").json()["result"]["tools"]}

        workout = tools["training_update_workout"]
        self.assertEqual(workout["required"], ["workout"])
        self.assertEqual(workout["properties"]["name"]["maxLength"], 100)  # Workout.name, through WorkoutForm
        sets = tools["training_update_planned_exercise"]["properties"]["sets"]["items"]
        self.assertEqual(sets["properties"]["reps_min"], {"type": "integer", "minimum": 1, "maximum": 999})
        self.assertEqual(sets["properties"]["type"]["enum"], ["warmup", "working"])
        self.assertEqual(sets["required"], ["reps_min"])
        added = tools["training_add_exercise"]
        self.assertEqual(added["required"], ["name"])
        self.assertEqual(added["properties"]["kind"]["default"], "weighted")
        self.assertIn("glutes", added["properties"]["primary"]["items"]["enum"])

    def test_an_account_that_cannot_open_training_gets_no_training_tool(self) -> None:
        self.as_user(User.objects.create_user("stranger"))

        self.assertFalse({name for name in self.names() if name.startswith("training_")})
        text, is_error = self.call("training_plan")
        self.assertTrue(is_error)
        self.assertIn("training:read", text)

    def test_bad_arguments_say_what_to_use(self) -> None:
        planned = self.upper.exercises.get()
        cases: list[tuple[str, dict[str, Any], str]] = [
            ("training_plan", {"workout": "x"}, 'like "wo12"'),
            (
                "training_add_workout",
                {"program": f"prog{self.program.pk}", "name": "  "},
                '"name": This field is required',
            ),
            ("training_add_workout", {"program": f"prog{self.program.pk}", "name": "x" * 101}, "at most 100"),
            ("training_update_program", {"program": f"prog{self.program.pk}"}, 'Give "name" or "activate"'),
            (
                "training_update_program",
                {"program": f"prog{self.program.pk}", "activate": False},
                'Give "name" or "activate"',
            ),
            ("training_update_planned_exercise", {"planned": f"pe{planned.pk}", "sets": []}, "a list of objects"),
            (
                "training_update_planned_exercise",
                {"planned": f"pe{planned.pk}", "sets": [{"reps_min": 8, "reps_max": 6}]},
                "Row 1: The most reps can't be fewer",
            ),
            (
                "training_update_planned_exercise",
                {"planned": f"pe{planned.pk}", "sets": [{"reps_min": 5, "count": 10}] * 4},
                "At most 30 rows",
            ),
            ("training_add_planned_exercise", {"workout": f"wo{self.upper.pk}", "exercise": "ex999"}, "no exercise"),
            (
                "training_add_exercise",
                {"name": "Lunge", "primary": ["legs"]},
                "legs is not one of the available choices",
            ),
            ("training_add_exercise", {"name": "bench PRESS"}, "already has Bench press"),
        ]
        for name, arguments, message in cases:
            with self.subTest(name=name, arguments=arguments):
                text, is_error = self.call(name, **arguments)
                self.assertTrue(is_error)
                self.assertIn(message, text)


class ReadTests(TrainingToolCase):
    def test_the_plan_has_a_row_per_planned_exercise_and_names_the_next_workout(self) -> None:
        train(self.upper, day(0), {self.bench: [(10, "40")]})

        text = self.text("training_plan")

        table = rows(text)
        self.assertEqual(table[0], ["program", "workout", "planned", "exercise", "sets", "workout_note"])
        bench = self.upper.exercises.get()
        program = f"prog{self.program.pk} Upper/Lower (active)"
        self.assertEqual(
            table[1],
            [program, f"wo{self.upper.pk} 1. Upper A", f"pe{bench.pk} 1", f"ex{self.bench.pk} Bench press"]
            + ["1x10 warm-up, 2x6-8", "-"],
        )
        self.assertEqual(table[2], [program, f"wo{self.lower.pk} 2. Lower A", "-", "-", "-", "-"])
        self.assertIn(f"next workout of the active program: wo{self.lower.pk} Lower A", text)

    def test_the_plan_is_only_the_callers_own(self) -> None:
        hers = make_workout(make_program("Hers", user=lifter("her")), "Her day")

        self.assertNotIn("Her", self.text("training_plan"))
        text, is_error = self.call("training_plan", workout=f"wo{hers.pk}")
        self.assertTrue(is_error)
        self.assertIn(f"You have no workout wo{hers.pk}", text)

    def test_the_catalogue_lists_muscles_and_filters(self) -> None:
        ExerciseMuscle.objects.create(exercise=self.bench, muscle="chest")
        ExerciseMuscle.objects.create(exercise=self.bench, muscle="triceps", role=ExerciseMuscle.Role.SECONDARY)
        Exercise.objects.create(name="Bench dip", archived=True)

        table = rows(self.text("training_exercises", query="bench"))

        self.assertEqual(
            table,
            [
                ["id", "name", "kind", "load", "primary", "secondary", "in_my_workouts"],
                [f"ex{self.bench.pk}", "Bench press", "weighted", "-", "chest", "triceps", "1"],
            ],
        )
        self.assertEqual(len(rows(self.text("training_exercises", muscle="triceps"))), 2)
        archived = rows(self.text("training_exercises", query="bench", include_archived=True))
        self.assertEqual([row[1] for row in archived[1:]], ["Bench dip", "Bench press"])
        self.assertEqual(archived[1][-1], "yes")


class BuildTests(TrainingToolCase):
    def test_a_plan_is_built_from_nothing(self) -> None:
        self.text("training_add_program", name="Full body", activate=True)
        program = Program.objects.get(name="Full body")
        self.assertTrue(program.active)
        self.program.refresh_from_db()
        self.assertFalse(self.program.active)

        self.text("training_add_workout", program=f"prog{program.pk}", name="Day 1", note="Short rests")
        workout = program.workouts.get()
        self.text("training_add_planned_exercise", workout=f"wo{workout.pk}", exercise=f"ex{self.row.pk}")
        text = self.text(
            "training_add_planned_exercise",
            workout=f"wo{workout.pk}",
            exercise="Pull-up",
            kind="bodyweight",
            sets=[{"type": "warmup", "reps_min": 5}, {"reps_min": 6, "reps_max": 10, "count": 2}],
            position=1,
        )

        pull_up = Exercise.objects.get(name="Pull-up")
        self.assertIn(f"Added ex{pull_up.pk} Pull-up to the catalogue (kind bodyweight, load added)", text)
        self.assertTrue(pull_up.muscles.exists())  # suggested from the name
        self.assertEqual(
            self.planned(workout),
            [
                ("Pull-up", [("warmup", 5, 5), ("working", 6, 10), ("working", 6, 10)]),
                ("Barbell row", [("working", 8, 12)] * 3),
            ],
        )
        self.assertIn("Short rests", text)

    def test_planned_exercises_and_workouts_change_and_move(self) -> None:
        bench = self.upper.exercises.get()
        row = PlannedExercise.objects.create(workout=self.upper, position=2, exercise=self.row)

        self.text("training_update_planned_exercise", planned=f"pe{row.pk}", sets=[{"reps_min": 5}], position=1)
        self.text("training_update_workout", workout=f"wo{self.lower.pk}", name="Legs", note="", position=1)

        self.assertEqual(
            self.planned(self.upper),
            [
                ("Barbell row", [("working", 5, 5)]),
                ("Bench press", [("warmup", 10, 10), ("working", 6, 8), ("working", 6, 8)]),
            ],
        )
        self.assertEqual(list(self.program.workouts.values_list("name", flat=True)), ["Legs", "Upper A"])
        self.text("training_remove_planned_exercise", planned=f"pe{bench.pk}")
        self.assertEqual([name for name, _ in self.planned(self.upper)], ["Barbell row"])

    def test_deleting_keeps_logged_sessions(self) -> None:
        session = train(self.upper, day(0), {self.bench: [(10, "40")]})

        self.text("training_delete_workout", workout=f"wo{self.upper.pk}")
        self.assertEqual(list(self.program.workouts.values_list("name", "position")), [("Lower A", 1)])
        self.text("training_delete_program", program=f"prog{self.program.pk}")

        self.assertFalse(Program.objects.exists())
        session.refresh_from_db()
        self.assertEqual(session.exercises.count(), 1)

    def test_an_archived_exercise_is_brought_back_by_whoever_may_change_the_catalogue(self) -> None:
        self.row.archived = True
        self.row.save()

        self.text("training_add_planned_exercise", workout=f"wo{self.lower.pk}", exercise="barbell row")

        self.row.refresh_from_db()
        self.assertFalse(self.row.archived)


class OwnershipTests(TrainingToolCase):
    """Someone else's ids are never found, so none of her plan is read, changed or deleted."""

    def test_no_tool_reaches_another_persons_plan(self) -> None:
        her_program = make_program("Hers", user=lifter("her"))
        her_workout = make_workout(her_program, "Her day", [(self.bench, [WORK_6_8])])
        her_planned = her_workout.exercises.get()
        before = (self.planned(her_workout), her_program.name, her_workout.name)
        calls: list[tuple[str, dict[str, Any]]] = [
            ("training_plan", {"program": f"prog{her_program.pk}"}),
            ("training_update_program", {"program": f"prog{her_program.pk}", "name": "Mine", "activate": True}),
            ("training_delete_program", {"program": f"prog{her_program.pk}"}),
            ("training_add_workout", {"program": f"prog{her_program.pk}", "name": "Extra"}),
            ("training_update_workout", {"workout": f"wo{her_workout.pk}", "name": "Mine"}),
            ("training_delete_workout", {"workout": f"wo{her_workout.pk}"}),
            ("training_add_planned_exercise", {"workout": f"wo{her_workout.pk}", "exercise": "Bench press"}),
            ("training_update_planned_exercise", {"planned": f"pe{her_planned.pk}", "sets": [{"reps_min": 1}]}),
            ("training_remove_planned_exercise", {"planned": f"pe{her_planned.pk}"}),
        ]
        for name, arguments in calls:
            with self.subTest(tool=name):
                text, is_error = self.call(name, **arguments)
                self.assertTrue(is_error)
                self.assertIn("You have no", text)
        her_program.refresh_from_db()
        her_workout.refresh_from_db()
        self.assertEqual((self.planned(her_workout), her_program.name, her_workout.name), before)
        self.assertTrue(her_program.active)  # hers before, hers still
        self.assertEqual(her_program.workouts.count(), 1)

    def test_activating_leaves_her_active_program_alone(self) -> None:
        hers = make_program("Hers", user=lifter("her"))
        mine = Program.objects.create(user=self.user, name="Second")

        self.text("training_update_program", program=f"prog{mine.pk}", activate=True)

        hers.refresh_from_db()
        self.assertTrue(hers.active)
        self.assertEqual(list(Program.objects.of(self.user).filter(active=True)), [mine])


class TenantTests(TrainingToolCase):
    """The training tenant builds her plan and adds exercises; the shared catalogue is otherwise left alone."""

    def setUp(self) -> None:
        super().setUp()
        tenant = User.objects.create_user("tenant")
        tenant.groups.add(Group.objects.get(name=TENANT_GROUP))
        self.as_user(tenant)
        self.mine = Workout.objects.create(
            program=Program.objects.create(user=tenant, name="Mine", active=True), position=1, name="Day"
        )

    def test_she_builds_her_plan_and_adds_exercises(self) -> None:
        self.assertIn("training_add_exercise", self.names())
        self.text("training_add_exercise", name="Hip thrust", primary=["glutes"], secondary=["hamstrings"])
        self.text("training_add_planned_exercise", workout=f"wo{self.mine.pk}", exercise="Hip thrust")
        self.text("training_add_planned_exercise", workout=f"wo{self.mine.pk}", exercise="Goblet squat")

        self.assertEqual([name for name, _ in self.planned(self.mine)], ["Hip thrust", "Goblet squat"])
        thrust = Exercise.objects.get(name="Hip thrust")
        self.assertEqual(
            dict(thrust.muscles.values_list("muscle", "role")), {"glutes": "primary", "hamstrings": "secondary"}
        )

    def test_she_cannot_bring_back_an_archived_exercise(self) -> None:
        self.row.archived = True
        self.row.save()

        text, is_error = self.call("training_add_planned_exercise", workout=f"wo{self.mine.pk}", exercise="Barbell row")

        self.assertTrue(is_error)
        self.assertIn("Barbell row is archived", text)
        self.row.refresh_from_db()
        self.assertTrue(self.row.archived)
        self.assertFalse(self.mine.exercises.exists())

    def test_without_adding_she_only_plans_from_the_catalogue(self) -> None:
        self.user.groups.clear()
        self.user.user_permissions.add(
            *Group.objects.get(name=TENANT_GROUP).permissions.filter(codename="open_training")
        )
        self.user = User.objects.get(pk=self.user.pk)  # forget the cached permissions

        self.assertNotIn("training_add_exercise", self.names())
        text, is_error = self.call("training_add_planned_exercise", workout=f"wo{self.mine.pk}", exercise="Lunge")
        self.assertTrue(is_error)
        self.assertIn("may not add one", text)
        self.text("training_add_planned_exercise", workout=f"wo{self.mine.pk}", exercise=f"ex{self.bench.pk}")
        self.assertFalse(Exercise.objects.filter(name="Lunge").exists())
        self.assertEqual([name for name, _ in self.planned(self.mine)], ["Bench press"])
