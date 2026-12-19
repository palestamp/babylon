from django.contrib.auth.models import User
from django.test import TestCase

from training.models import Exercise, PlannedExercise, Program, SetType, WorkoutSession
from training.services.planning import (
    SetRow,
    activate_program,
    add_exercise,
    add_planned_exercise,
    add_workout,
    create_program,
    delete_exercise,
    delete_program,
    delete_workout,
    edit_planned_exercise,
    edit_program,
    edit_workout,
    exercise_for,
    find_or_create_exercise,
    move_planned_exercise,
    move_workout,
    plan_exercise,
    remove_planned_exercise,
    save_planned_sets,
)
from training.services.sessions import TrainingError

from .factories import WORK_6_8, day, lifter, make_exercise, make_program, make_workout, train


class ProgramTests(TestCase):
    def test_the_first_program_is_active_and_later_ones_are_not(self) -> None:
        first, second = create_program(lifter(), "Upper/Lower"), create_program(lifter(), "5/3/1")

        self.assertEqual((first.active, second.active), (True, False))

    def test_activating_one_program_deactivates_the_other(self) -> None:
        first, second = create_program(lifter(), "Upper/Lower"), create_program(lifter(), "5/3/1")

        activate_program(second)

        self.assertEqual(list(Program.objects.filter(active=True)), [second])
        first.refresh_from_db()
        self.assertFalse(first.active)

    def test_editing_renames_and_activates(self) -> None:
        first, second = create_program(lifter(), "Upper/Lower"), create_program(lifter(), "5/3/1")

        edit_program(second, "Wendler", activate=True)

        second.refresh_from_db()
        self.assertEqual((second.name, second.active), ("Wendler", True))
        first.refresh_from_db()
        self.assertFalse(first.active)

    def test_deleting_keeps_sessions(self) -> None:
        program = make_program()
        session = train(make_workout(program, "A"), day(0), {})

        delete_program(program)

        session.refresh_from_db()
        self.assertEqual((session.workout, session.title), (None, "A"))

    def test_a_new_program_may_be_made_the_active_one(self) -> None:
        create_program(lifter(), "Upper/Lower")

        second = create_program(lifter(), "5/3/1", activate=True)

        self.assertEqual(list(Program.objects.filter(active=True)), [second])


class WorkoutTests(TestCase):
    def setUp(self) -> None:
        self.program = make_program()
        self.a, self.b, self.c = (add_workout(self.program, name) for name in "ABC")

    def order(self) -> list[tuple[int, str]]:
        return list(self.program.workouts.values_list("position", "name"))

    def test_workouts_are_added_at_the_end(self) -> None:
        self.assertEqual(self.order(), [(1, "A"), (2, "B"), (3, "C")])

    def test_moving_swaps_neighbours_and_refuses_past_the_ends(self) -> None:
        move_workout(self.c, -1)
        self.assertEqual(self.order(), [(1, "A"), (2, "C"), (3, "B")])

        with self.assertRaisesMessage(TrainingError, "already first"):
            move_workout(self.a, -1)
        with self.assertRaisesMessage(TrainingError, "already last"):
            move_workout(self.b, 1)

    def test_editing_changes_what_is_given_and_places_it(self) -> None:
        edit_workout(self.c, note="Heavy", position=1)
        self.assertEqual(self.order(), [(1, "C"), (2, "A"), (3, "B")])
        self.c.refresh_from_db()
        self.assertEqual((self.c.name, self.c.note), ("C", "Heavy"))

        edit_workout(self.c, name="Legs", position=99)
        self.assertEqual(self.order(), [(1, "A"), (2, "B"), (3, "Legs")])
        with self.assertRaisesMessage(TrainingError, "start at 1"):
            edit_workout(self.a, position=0)

    def test_deleting_closes_the_gap_and_keeps_sessions(self) -> None:
        session = train(self.b, day(0), {})

        delete_workout(self.b)

        self.assertEqual(self.order(), [(1, "A"), (2, "C")])
        session.refresh_from_db()
        self.assertEqual((session.workout, session.title), (None, "B"))


class PlannedExerciseTests(TestCase):
    def setUp(self) -> None:
        self.workout = make_workout(make_program(), "Upper A")

    def test_find_or_create_ignores_case_and_spacing_and_brings_back_archived(self) -> None:
        bench = make_exercise("Bench press")
        bench.archived = True
        bench.save()

        found = find_or_create_exercise("  bench   PRESS ", Exercise.Kind.BODYWEIGHT)

        self.assertEqual(found, bench)
        self.assertFalse(found.archived)
        self.assertEqual(found.kind, Exercise.Kind.WEIGHTED)

    def test_find_or_create_makes_a_new_one_of_the_given_kind(self) -> None:
        dips = find_or_create_exercise("Dips", Exercise.Kind.BODYWEIGHT)

        self.assertEqual((dips.name, dips.kind), ("Dips", Exercise.Kind.BODYWEIGHT))
        with self.assertRaisesMessage(TrainingError, "needs a name"):
            find_or_create_exercise("   ", Exercise.Kind.WEIGHTED)

    def test_a_new_planned_exercise_starts_with_three_sets_of_8_to_12(self) -> None:
        planned = add_planned_exercise(self.workout, make_exercise("Bench press"))

        self.assertEqual(planned.position, 1)
        self.assertEqual(
            list(planned.sets.values_list("position", "type", "reps_min", "reps_max")),
            [(1, SetType.WORKING, 8, 12), (2, SetType.WORKING, 8, 12), (3, SetType.WORKING, 8, 12)],
        )

    def test_saving_replaces_the_sets_in_order(self) -> None:
        planned = add_planned_exercise(self.workout, make_exercise("Bench press"))

        save_planned_sets(planned, [SetRow(SetType.WARMUP, 10, 10), SetRow(SetType.WORKING, 5, 5)])

        self.assertEqual(
            list(planned.sets.values_list("position", "type", "reps_min", "reps_max")),
            [(1, SetType.WARMUP, 10, 10), (2, SetType.WORKING, 5, 5)],
        )
        with self.assertRaisesMessage(TrainingError, "at least one set"):
            save_planned_sets(planned, [])

    def test_moving_and_removing_keep_places_dense(self) -> None:
        bench, row, curl = (
            add_planned_exercise(self.workout, make_exercise(name)) for name in ("Bench press", "Row", "Curl")
        )

        move_planned_exercise(curl, -1)
        remove_planned_exercise(bench)

        self.assertEqual(
            list(self.workout.exercises.values_list("position", "exercise__name")), [(1, "Curl"), (2, "Row")]
        )
        with self.assertRaisesMessage(TrainingError, "already last"):
            move_planned_exercise(PlannedExercise.objects.get(pk=row.pk), 1)

    def test_placing_keeps_places_dense(self) -> None:
        bench, row, curl = (
            add_planned_exercise(self.workout, make_exercise(name)) for name in ("Bench press", "Row", "Curl")
        )

        edit_planned_exercise(curl, [SetRow(type=SetType.WORKING, reps_min=5, reps_max=5)], position=2)

        self.assertEqual(
            list(self.workout.exercises.values_list("position", "exercise__name")),
            [(1, "Bench press"), (2, "Curl"), (3, "Row")],
        )
        self.assertEqual(list(curl.sets.values_list("reps_min", "reps_max")), [(5, 5)])

    def test_planning_by_name_saves_nothing_when_anything_is_refused(self) -> None:
        planned = plan_exercise(lifter(), self.workout, "Pull-up", "bodyweight", position=1)
        self.assertEqual((planned.exercise.name, planned.position, planned.sets.count()), ("Pull-up", 1, 3))

        with self.assertRaisesMessage(TrainingError, "at least one set"):
            plan_exercise(lifter(), self.workout, "Dips", "bodyweight", sets=[])
        self.assertFalse(Exercise.objects.filter(name="Dips").exists())
        self.assertEqual(self.workout.exercises.count(), 1)

    def test_who_may_add_or_bring_back_an_exercise(self) -> None:
        stranger = User.objects.create_user("stranger")
        Exercise.objects.create(name="Lunge", archived=True)

        with self.assertRaisesMessage(TrainingError, "may not add one"):
            exercise_for(stranger, "Dips", "bodyweight")
        with self.assertRaisesMessage(TrainingError, "Lunge is archived"):
            exercise_for(stranger, "lunge", "weighted")
        self.assertFalse(exercise_for(lifter(), "lunge", "weighted").archived)


class AddExerciseTests(TestCase):
    def test_a_new_one_gets_the_muscles_its_name_suggests(self) -> None:
        bench = add_exercise("  Bench   press ", Exercise.Kind.WEIGHTED)

        self.assertEqual(bench.name, "Bench press")
        self.assertIn("chest", bench.muscles.values_list("muscle", flat=True))

    def test_given_muscles_replace_the_suggestion(self) -> None:
        bench = add_exercise("Bench press", Exercise.Kind.WEIGHTED, ["triceps"], [])

        self.assertEqual(dict(bench.muscles.values_list("muscle", "role")), {"triceps": "primary"})

    def test_a_name_already_there_is_refused_whatever_its_case(self) -> None:
        make_exercise("Bench press")

        with self.assertRaisesMessage(TrainingError, "already has Bench press"):
            add_exercise("bench PRESS", Exercise.Kind.WEIGHTED)
        with self.assertRaisesMessage(TrainingError, "Not a muscle group"):
            add_exercise("Dips", Exercise.Kind.BODYWEIGHT, ["arms"])
        self.assertFalse(Exercise.objects.filter(name="Dips").exists())


class DeleteExerciseTests(TestCase):
    def test_an_unused_exercise_is_deleted(self) -> None:
        delete_exercise(make_exercise("Curl"))

        self.assertFalse(Exercise.objects.exists())

    def test_one_in_a_workout_or_a_session_is_refused(self) -> None:
        squat, dips = make_exercise("Back squat"), make_exercise("Dips")
        make_workout(make_program(), "Lower A", [(squat, [WORK_6_8])])
        train(None, day(0), {dips: [(8, None)]})

        for exercise in (squat, dips):
            with self.subTest(exercise=exercise.name), self.assertRaisesMessage(TrainingError, "archive it"):
                delete_exercise(exercise)
        self.assertEqual(WorkoutSession.objects.count(), 1)
