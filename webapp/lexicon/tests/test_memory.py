"""The memory model (`services/memory.py`): intervals, and agreement with the reference FSRS-6 package."""

import ast
from pathlib import Path
from unittest import TestCase

from lexicon.services import memory
from lexicon.services.memory import Memory

# Answers as (knew, days since the previous one) and, after each, the stability, difficulty and interval that the
# reference package gives: `fsrs` 6.3.4, Scheduler(learning_steps=(), relearning_steps=(), enable_fuzzing=False,
# maximum_interval=365), "knew" as Good and "forgot" as Again.
REFERENCE = {
    "steady": [
        (True, 0, 2.3065, 2.118104, 2),
        (True, 2, 10.964332, 2.111214, 11),
        (True, 11, 46.280217, 2.104331, 46),
        (True, 46, 162.862202, 2.097455, 163),
    ],
    "rocky": [
        (False, 0, 0.212, 6.4133, 1),
        (True, 1, 1.886788, 6.402115, 2),
        (False, 5, 0.57163, 8.802628, 1),
        (True, 3, 2.495214, 8.789054, 2),
        (False, 20, 0.809803, 9.587199, 1),
        (False, 1, 0.263477, 9.849543, 1),
        (True, 9, 1.24263, 9.834922, 1),
    ],
    "late": [
        (True, 0, 2.3065, 2.118104, 2),
        (True, 40, 40.720423, 2.111214, 41),
        (True, 400, 390.063984, 2.104331, 365),
        (False, 900, 7.09358, 7.389976, 7),
    ],
}


def intervals(answers: str) -> list[int]:
    """The interval after each answer (G knew, A forgot), each review on the day it is due."""
    state: Memory | None = None
    days = 0
    given = []
    for answer in answers:
        state = memory.after(state, days, knew=answer == "G")
        days = memory.interval(state)
        given.append(days)
    return given


class MemoryTests(TestCase):
    def test_the_model_imports_neither_django_nor_the_models(self) -> None:
        tree = ast.parse(Path(memory.__file__).read_text())
        names = [alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names]
        names += [("." * n.level) + (n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertEqual([n for n in names if n.startswith(("django", ".")) or "models" in n], [])

    def test_it_agrees_with_the_reference_package(self) -> None:
        for name, run in REFERENCE.items():
            state: Memory | None = None
            for step, (knew, days, stability, difficulty, interval) in enumerate(run):
                state = memory.after(state, days, knew=knew)
                with self.subTest(run=name, step=step):
                    self.assertAlmostEqual(state.stability, stability, places=5)
                    self.assertAlmostEqual(state.difficulty, difficulty, places=5)
                    self.assertEqual(memory.interval(state), interval)

    def test_intervals_grow_and_forgetting_shortens_them(self) -> None:
        self.assertEqual(intervals("GGGGG"), [2, 11, 46, 163, 365])
        self.assertEqual(intervals("AGGGGG"), [1, 2, 6, 17, 44, 102])
        self.assertEqual(intervals("GGGAGGG"), [2, 11, 46, 3, 8, 19, 42])

    def test_the_interval_is_where_recall_falls_to_nine_in_ten(self) -> None:
        state = Memory(stability=20, difficulty=5)
        self.assertEqual(memory.interval(state), 20)
        self.assertAlmostEqual(memory.recall(state, 20), 0.9)
        self.assertEqual(memory.recall(state, 0), 1)

    def test_knowing_a_word_late_earns_more_than_on_time(self) -> None:
        state = Memory(stability=10, difficulty=5)
        on_time = memory.after(state, 10, knew=True)
        late = memory.after(state, 30, knew=True)
        self.assertGreater(late.stability, on_time.stability)

    def test_the_limits(self) -> None:
        self.assertEqual(memory.interval(Memory(stability=0.01, difficulty=5)), 1)
        self.assertEqual(memory.interval(Memory(stability=5000, difficulty=5)), memory.MAX_INTERVAL)
        state: Memory | None = None
        for _ in range(30):
            state = memory.after(state, 30, knew=False)
            self.assertGreaterEqual(state.stability, memory.MIN_STABILITY)
            self.assertLessEqual(state.difficulty, memory.MAX_DIFFICULTY)
        easy = Memory(stability=1, difficulty=memory.MIN_DIFFICULTY)
        self.assertGreaterEqual(memory.after(easy, 1, knew=True).difficulty, memory.MIN_DIFFICULTY)
