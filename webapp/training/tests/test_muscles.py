"""An exercise's muscles (suggested, set, filled in) and the load read from the log through them."""

from datetime import timedelta

from django.test import TestCase

from training.models import ExerciseMuscle, SessionSet, SetType
from training.services import muscle_load, muscles
from training.services.common import TrainingError
from training.services.planning import find_or_create_exercise
from training.services.sessions import log_set, start_session, swap_exercise

from .factories import WARMUP_10, WORK_6_8, day, lifter, make_exercise, make_program, make_workout


def roles(exercise_id: int) -> dict[str, str]:
    return dict(ExerciseMuscle.objects.filter(exercise_id=exercise_id).values_list("muscle", "role"))


class SuggestionTests(TestCase):
    def test_common_names_get_their_muscles_and_the_most_specific_rule_wins(self) -> None:
        cases = {
            "Bench press": (["chest"], ["front_delts", "triceps"]),
            "Romanian deadlift": (["hamstrings", "glutes"], ["lower_back"]),
            "Deadlift": (["glutes", "hamstrings", "lower_back"], ["quads", "upper_back", "forearms"]),
            "Leg curl": (["hamstrings"], []),
            "EZ-bar curl": (["biceps"], ["forearms"]),
            "Pull-up": (["lats"], ["biceps", "upper_back"]),
            "Face pull": (["rear_delts"], ["upper_back"]),
            "Upright row": (["side_delts", "upper_back"], ["biceps"]),
            "Bench dip": (["triceps", "chest"], ["front_delts"]),
            "Snatch": ([], []),
        }
        for name, expected in cases.items():
            with self.subTest(name):
                self.assertEqual(muscles.suggest(name), expected)

    def test_describing_muscles_puts_primary_first(self) -> None:
        self.assertEqual(
            muscles.describe({"triceps": "secondary", "chest": "primary", "front_delts": "secondary"}),
            "Chest; also front delts, triceps",
        )
        self.assertEqual(muscles.describe({"abs": "secondary"}), "Also abs")
        self.assertEqual(muscles.describe({}), "")


class SetMusclesTests(TestCase):
    def setUp(self) -> None:
        self.bench = make_exercise("Bench press")

    def test_setting_replaces_and_refuses_a_muscle_twice_or_an_unknown_one(self) -> None:
        muscles.set_muscles(self.bench, ["chest"], ["triceps"])
        muscles.set_muscles(self.bench, ["chest"], ["front_delts"])
        self.assertEqual(roles(self.bench.pk), {"chest": "primary", "front_delts": "secondary"})

        with self.assertRaisesMessage(TrainingError, "either primary or secondary"):
            muscles.set_muscles(self.bench, ["chest"], ["chest"])
        with self.assertRaisesMessage(TrainingError, "Not a muscle group: neck"):
            muscles.set_muscles(self.bench, ["neck"], [])
        self.assertEqual(len(roles(self.bench.pk)), 2)

    def test_filling_in_suggestions_only_touches_exercises_without_muscles(self) -> None:
        muscles.set_muscles(self.bench, ["triceps"], [])
        squat, snatch = make_exercise("Back squat"), make_exercise("Snatch")

        self.assertEqual(muscles.fill_suggestions(), 1)

        self.assertEqual(roles(self.bench.pk), {"triceps": "primary"})  # yours stays
        self.assertEqual(roles(squat.pk)["quads"], "primary")
        self.assertEqual(roles(snatch.pk), {})
        self.assertEqual(muscles.without_muscles(), [snatch])

    def test_a_new_exercise_gets_its_suggestion_and_an_existing_one_is_left_alone(self) -> None:
        created = find_or_create_exercise("Lateral raise", "weighted")
        found = find_or_create_exercise("bench press", "weighted")

        self.assertEqual(roles(created.pk), {"side_delts": "primary"})
        self.assertEqual(found, self.bench)
        self.assertEqual(roles(self.bench.pk), {})


class MuscleLoadTests(TestCase):
    def setUp(self) -> None:
        self.bench = find_or_create_exercise("Bench press", "weighted")  # chest; also front delts, triceps
        self.curl = find_or_create_exercise("Barbell curl", "weighted")  # biceps; also forearms
        self.workout = make_workout(
            make_program(),
            "Upper A",
            [(self.bench, [WARMUP_10, WORK_6_8, WORK_6_8, WORK_6_8]), (self.curl, [WORK_6_8])],
        )

    def done(self, session_set: SessionSet, rir: int | None = None) -> None:
        log_set(session_set, 8, None, now=day(0), reps_in_reserve=rir)

    def test_the_load_counts_done_working_sets_with_secondary_muscles_at_half(self) -> None:
        session = start_session(lifter(), self.workout, now=day(0))
        bench, curl = session.exercises.all()
        for session_set in bench.sets.all():  # the warm-up too: it doesn't count
            self.done(session_set)
        # the curl's set is not done

        overview = muscle_load.overview(lifter(), now=day(0) + timedelta(hours=1))

        week = {row.muscle: row.this_week for row in overview.rows}
        self.assertEqual((week["chest"], week["front_delts"], week["triceps"], week["biceps"]), (3, 1.5, 1.5, 0))
        self.assertTrue(overview.has_muscles)
        self.assertEqual(len(overview.weeks), muscle_load.HISTORY_WEEKS)
        chest = next(row for row in overview.rows if row.muscle == "chest")
        self.assertFalse(chest.state.ready)
        self.assertEqual(chest.history[-1], 3)
        self.assertEqual(chest.last_week, 0)

    def test_a_swap_counts_for_the_exercise_done(self) -> None:
        session = start_session(lifter(), self.workout, now=day(0))
        curl = session.exercises.get(exercise=self.curl)
        swap_exercise(curl, find_or_create_exercise("Triceps pushdown", "weighted"))
        self.done(curl.sets.get())

        week = {row.muscle: row.this_week for row in muscle_load.overview(lifter(), now=day(0)).rows}

        self.assertEqual((week["biceps"], week["triceps"]), (0, 1))

    def test_readiness_lists_a_workouts_recovering_muscles_soonest_first(self) -> None:
        session = start_session(lifter(), self.workout, now=day(0))
        for session_set in session.exercises.get(exercise=self.bench).sets.filter(type=SetType.WORKING):
            self.done(session_set, rir=0)
        other = make_workout(self.workout.program, "Lower A")
        workouts = list(type(self.workout).objects.prefetch_related("exercises").order_by("position"))

        ready = muscle_load.readiness(lifter(), workouts, now=day(1))

        self.assertEqual([label for label, _ in ready[self.workout.pk].recovering], ["front delts", "triceps", "chest"])
        self.assertTrue(ready[self.workout.pk].has_muscles)
        self.assertEqual(ready[other.pk].recovering, [])
        self.assertFalse(ready[other.pk].has_muscles)
        self.assertEqual(muscle_load.readiness(lifter(), workouts, now=day(5))[self.workout.pk].recovering, [])
