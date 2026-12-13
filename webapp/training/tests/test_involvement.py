from django.test import TestCase

from training.services import body_map, involvement
from training.services.involvement import ROTATION, SESSION
from training.services.muscles import set_muscles

from .factories import WARMUP_10, WORK_6_8, lifter, make_exercise, make_program, make_workout


class WorkoutSetsTests(TestCase):
    def setUp(self) -> None:
        self.bench = make_exercise("Bench press")
        set_muscles(self.bench, ["chest"], ["front_delts", "triceps"])
        self.squat = make_exercise("Squat")
        set_muscles(self.squat, ["quads", "glutes"], [])
        self.bare = make_exercise("Something new")  # no muscles yet
        program = make_program()
        self.upper = make_workout(
            program, "Upper", [(self.bench, [WARMUP_10, WORK_6_8, WORK_6_8, WORK_6_8]), (self.bare, [WORK_6_8])]
        )
        self.lower = make_workout(program, "Lower", [(self.squat, [WORK_6_8] * 4), (self.bench, [WORK_6_8])])
        self.empty = make_workout(program, "Empty")

    def test_working_sets_count_one_for_a_primary_muscle_and_half_for_a_secondary_one(self) -> None:
        sets = involvement.workout_sets(lifter())

        self.assertEqual(sets[self.upper.pk], {"chest": 3.0, "front_delts": 1.5, "triceps": 1.5})  # no warm-up
        self.assertEqual(
            sets[self.lower.pk], {"quads": 4.0, "glutes": 4.0, "chest": 1.0, "front_delts": 0.5, "triceps": 0.5}
        )
        self.assertNotIn(self.empty.pk, sets)

    def test_only_the_workouts_asked_for(self) -> None:
        self.assertEqual(list(involvement.workout_sets(lifter(), [self.lower.pk])), [self.lower.pk])

    def test_a_program_sums_its_workouts(self) -> None:
        sets = involvement.workout_sets(lifter())

        summed = involvement.total(sets.get(w.pk, {}) for w in (self.upper, self.lower, self.empty))

        self.assertEqual(summed["chest"], 4.0)
        self.assertEqual(summed["quads"], 4.0)
        self.assertEqual(summed["triceps"], 2.0)


class ShadingTests(TestCase):
    def test_a_session_is_shaded_up_to_the_reference_sessions_six_sets(self) -> None:
        levels = [involvement.level(count, SESSION) for count in (0, 0.5, 2, 2.5, 4, 4.5, 6, 6.5, 12)]
        self.assertEqual(levels, [0, 1, 1, 2, 2, 3, 3, 4, 4])

    def test_a_rotation_is_shaded_in_the_weekly_bands(self) -> None:
        levels = [involvement.level(count, ROTATION) for count in (0, 4.5, 5, 9.5, 10, 20, 20.5)]
        self.assertEqual(levels, [0, 1, 2, 2, 3, 3, 4])

    def test_the_map_is_shaded_and_titled_and_the_summary_names_the_most_worked_first(self) -> None:
        result = involvement.involvement(
            {"triceps": 1.5, "chest": 7, "front_delts": 1.5, "quads": 0}, SESSION, body_map.MALE
        )

        self.assertFalse(result.empty)
        self.assertEqual(result.top, [("chest", 7), ("front delts", 1.5), ("triceps", 1.5)])  # ties in muscle order
        areas = {area.muscle: area for figure in result.figures for area in figure.areas if area.muscle}
        self.assertEqual(areas["chest"].level, 4)
        self.assertEqual(areas["chest"].title, "Chest: 7 sets")
        self.assertEqual((areas["quads"].level, areas["quads"].title), (0, ""))
        self.assertEqual(result.legend[0], (1, "up to 2"))

    def test_nothing_planned_is_empty(self) -> None:
        self.assertTrue(involvement.involvement({}, ROTATION, body_map.MALE).empty)

    def test_the_map_is_of_the_body_asked_for(self) -> None:
        for body, drawing in body_map.DRAWINGS.items():
            with self.subTest(body=body):
                figures = involvement.involvement({"chest": 3}, SESSION, body).figures
                self.assertEqual([f.box for f in figures], [drawing.boxes[view] for view in body_map.VIEWS])


class BodyMapGroupsTests(TestCase):
    def test_every_shape_is_in_exactly_one_group_with_a_unique_id(self) -> None:
        for body, views in body_map.AREAS.items():
            for view, areas in views.items():
                with self.subTest(body=body, view=view):
                    grouped = [d for _, _, paths in body_map.GROUPS[body][view] for d in paths]
                    self.assertCountEqual(grouped, [d for _, d in areas])
            ids = [ref for groups in body_map.GROUPS[body].values() for ref, _, _ in groups]
            self.assertEqual(len(ids), len(set(ids)))
