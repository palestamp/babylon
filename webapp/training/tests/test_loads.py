"""What the kg of a set mean: said wherever a weight shows, kept with each session, and only compared with the same."""

from decimal import Decimal
from typing import Any

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from training.models import Exercise, Load, WorkoutSession, loading
from training.services import loads, planning, stats
from training.services.last_time import last_sets
from training.services.sessions import finish_session, start_session, swap_exercise

from .factories import WORK_6_8, day, lifter, make_program, make_workout, train

NOW = day(27)


class WordsTests(SimpleTestCase):
    def test_a_set_says_what_its_kilos_are(self) -> None:
        for load, weight, said, volume in (
            ("", "60", "60 kg × 8", 480),
            (Load.TOTAL, "60", "60 kg total × 8", 480),
            (Load.PER_HAND, "22.5", "22.5 kg per hand × 8", 360),
            (Load.ADDED, "10", "+10 kg × 8", 80),
            (Load.ADDED, None, "BW × 8", 0),
            (Load.ASSISTANCE, "15", "15 kg assistance × 8", 0),
            (Load.ASSISTANCE, "0", "BW × 8", 0),
            (Load.TOTAL, None, "8 reps", 0),
        ):
            with self.subTest(said):
                kilos = Decimal(weight) if weight else None
                self.assertEqual(loads.performed(8, kilos, load), said)
                self.assertEqual(loads.volume(8, kilos, load), volume)

    def test_every_load_has_a_label_and_the_load_decides_the_kind(self) -> None:
        self.assertEqual(set(loads.FIELDS), {"", *Load.values})
        self.assertEqual(loading("weighted", "assistance"), ("bodyweight", "assistance"))
        self.assertEqual(loading("bodyweight", ""), ("bodyweight", "added"))
        self.assertEqual(loading("weighted", ""), ("weighted", ""))


class LoadCase(TestCase):
    def setUp(self) -> None:
        self.client.defaults["HTTP_HOST"] = "127.0.0.1"
        self.me = lifter()
        self.client.force_login(self.me)
        self.curl = planning.add_exercise("Curl", "weighted", load=Load.PER_HAND)
        self.pull_up = planning.add_exercise("Assisted pull-up", "weighted", load=Load.ASSISTANCE)
        self.workout = make_workout(make_program(), "A", [(self.curl, [WORK_6_8]), (self.pull_up, [WORK_6_8])])

    def post(self, name: str, pk: int | None = None, /, **data: Any) -> Any:
        return self.client.post(reverse(f"training:{name}", args=[] if pk is None else [pk]), data)

    def hints(self, session: WorkoutSession) -> list[Decimal | None]:
        return [found.weight for found in last_sets(session).values()]

    def change(self, load: str) -> None:
        self.post("exercise_edit", self.curl.pk, name="Curl", load=load)
        self.curl.refresh_from_db()
        self.assertEqual(self.curl.load, load)


class SessionTests(LoadCase):
    def test_the_page_says_it_beside_the_input_the_saved_set_and_last_time(self) -> None:
        train(self.workout, day(0), {self.curl: [(8, "20")], self.pull_up: [(6, "25")]})
        session = start_session(self.me, self.workout, now=day(2))
        page = self.client.get(reverse("training:session", args=[session.pk]))
        for text in (
            "kg / hand",
            "Set 1 weight per hand",
            "kg assist",
            "Set 1 weight of assistance",
            "use last 20 kg per hand × 8",
            "use last 25 kg assistance × 6",
        ):
            self.assertContains(page, text)

        item = session.exercises.get(exercise=self.pull_up)
        row = self.post("set_log", item.sets.get().pk, weight="20", reps="6")

        self.assertContains(row, "20 kg assistance × 6")
        self.assertContains(row, "last 25 kg assistance × 6")

    def test_assistance_may_be_left_out_and_a_weight_per_hand_may_not(self) -> None:
        session = start_session(self.me, self.workout, now=day(2))
        curl, pull_up = (item.sets.get() for item in session.exercises.all())

        self.assertContains(self.post("set_log", curl.pk, weight="", reps="8"), "Enter the weight.")
        self.assertContains(self.post("set_log", pull_up.pk, weight="", reps="8"), "BW × 8")

    def test_a_change_in_the_catalogue_counts_from_the_next_session(self) -> None:
        train(self.workout, day(0), {self.curl: [(8, "20")]})
        opened = start_session(self.me, self.workout, now=day(1))
        self.change(Load.TOTAL)

        self.assertEqual(opened.exercises.get(exercise=self.curl).convention, Load.PER_HAND)
        self.assertEqual(self.hints(opened), [Decimal(20)])
        finish_session(opened, now=day(1))
        history = self.client.get(reverse("training:exercise_history", args=[self.curl.pk]))
        self.assertContains(history, "20 kg per hand × 8")

        after = start_session(self.me, self.workout, now=day(2))
        self.assertEqual(after.exercises.get(exercise=self.curl).convention, Load.TOTAL)
        self.assertEqual(self.hints(after), [])  # 20 kg per hand is no hint for a total

    def test_a_hint_skips_the_visits_that_meant_something_else(self) -> None:
        train(self.workout, day(0), {self.curl: [(8, "20")]})
        self.change(Load.TOTAL)
        train(self.workout, day(1), {self.curl: [(8, "45")]})
        self.change(Load.PER_HAND)

        self.assertEqual(self.hints(start_session(self.me, self.workout, now=day(2))), [Decimal(20)])

    def test_a_swap_takes_the_other_exercises_load(self) -> None:
        item = start_session(self.me, self.workout, now=day(0)).exercises.get(exercise=self.curl)

        swap_exercise(item, self.pull_up)

        item.refresh_from_db()
        self.assertEqual(item.load, Load.ASSISTANCE)


class CatalogueTests(LoadCase):
    def test_naming_a_new_exercise_chooses_its_load(self) -> None:
        self.post("planned_add", self.workout.pk, name="Dumbbell press", load="per_hand")
        self.post("exercise_new", name="Band chin-up", load="assistance")
        self.post("exercise_new", name="Dip", kind="bodyweight")

        found = {e.name: (e.kind, e.load) for e in Exercise.objects.all()}
        self.assertEqual(found["Dumbbell press"], ("weighted", "per_hand"))
        self.assertEqual(found["Band chin-up"], ("bodyweight", "assistance"))
        self.assertEqual(found["Dip"], ("bodyweight", "added"))

    def test_a_load_changes_with_sets_logged_but_not_the_kind(self) -> None:
        train(self.workout, day(0), {self.curl: [(8, "20")]})
        self.change(Load.TOTAL)

        self.post("exercise_edit", self.curl.pk, name="Curl", load="added")

        self.curl.refresh_from_db()
        self.assertEqual((self.curl.kind, self.curl.load), ("weighted", "total"))

    def test_a_rename_alone_keeps_both(self) -> None:
        self.post("exercise_edit", self.pull_up.pk, name="Machine pull-up")

        self.pull_up.refresh_from_db()
        self.assertEqual((self.pull_up.kind, self.pull_up.load), ("bodyweight", "assistance"))

    def test_only_who_may_change_the_catalogue_changes_a_load(self) -> None:
        self.me.user_permissions.remove(*self.me.user_permissions.filter(codename="change_exercise"))

        self.assertEqual(self.post("exercise_edit", self.curl.pk, name="Curl", load="total").status_code, 403)


class StatsTests(LoadCase):
    def rows(self) -> dict[str, tuple[str, str]]:
        return {row.name: (row.now, row.change) for row in stats.stats(self.me, 13, NOW).exercises}

    def test_less_assistance_over_the_visits(self) -> None:
        for n, (first, second) in enumerate((("30", "35"), ("25", "30"), ("20", "27.5"))):
            train(self.workout, day(7 * n), {self.pull_up: [(6, first), (8, second)]})

        self.assertEqual(self.rows(), {"Assisted pull-up": ("20 kg assistance × 6", "10 kg less assistance")})

    def test_the_first_visit_without_assistance(self) -> None:
        train(self.workout, day(0), {self.pull_up: [(6, "10")]})
        train(self.workout, day(7), {self.pull_up: [(5, None), (8, "10")]})

        self.assertEqual(self.rows(), {"Assisted pull-up": ("BW × 5", "10 kg less assistance")})

    def test_visits_are_compared_with_those_that_meant_the_same(self) -> None:
        train(self.workout, day(0), {self.curl: [(8, "40")]})
        self.change(Load.TOTAL)
        train(self.workout, day(7), {self.curl: [(8, "45")]})
        train(self.workout, day(14), {self.curl: [(8, "50")]})

        self.assertEqual(self.rows(), {"Curl": ("50 kg total × 8", "+5 kg")})

    def test_the_weeks_kilos_count_both_hands_and_no_assistance(self) -> None:
        train(self.workout, day(21), {self.curl: [(8, "20")], self.pull_up: [(6, "25")]})

        self.assertEqual(stats.stats(self.me, 13, NOW).weeks_table[0]["lifted"], "320")
