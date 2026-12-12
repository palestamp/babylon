"""The muscles an exercise works: setting them, and suggesting them for common exercises by name.

A suggestion is a guess from the name ("Romanian deadlift": hamstrings and glutes, lower back secondary) that
pre-fills a new exercise; the catalogue is where it is corrected. A name the table doesn't know gets nothing."""

import re
from collections.abc import Collection

from django.db import transaction
from django.db.models import Exists, OuterRef

from ..models import Exercise, ExerciseMuscle, Muscle
from .common import TrainingError

M = Muscle

# Most specific first: the first rule whose phrase is a whole word sequence of the name wins. Names are matched
# lower case, with hyphens read as spaces ("Pull-up" is "pull up").
RULES: list[tuple[tuple[str, ...], tuple[Muscle, ...], tuple[Muscle, ...]]] = [
    (("romanian deadlift", "rdl", "stiff leg deadlift", "stiff legged deadlift", "good morning"),
     (M.HAMSTRINGS, M.GLUTES), (M.LOWER_BACK,)),
    (("deadlift", "rack pull"), (M.GLUTES, M.HAMSTRINGS, M.LOWER_BACK), (M.QUADS, M.UPPER_BACK, M.FOREARMS)),
    (("hip thrust", "glute bridge", "glute kickback"), (M.GLUTES,), (M.HAMSTRINGS,)),
    (("leg curl", "hamstring curl", "nordic"), (M.HAMSTRINGS,), ()),
    (("leg extension",), (M.QUADS,), ()),
    (("leg press", "hack squat"), (M.QUADS,), (M.GLUTES,)),
    (("split squat", "lunge", "lunges", "step up", "bulgarian"), (M.QUADS, M.GLUTES), (M.HAMSTRINGS,)),
    (("front squat", "goblet squat"), (M.QUADS,), (M.GLUTES, M.UPPER_BACK)),
    (("squat",), (M.QUADS, M.GLUTES), (M.HAMSTRINGS, M.LOWER_BACK)),
    (("calf", "calves"), (M.CALVES,), ()),
    (("rear delt", "reverse fly", "reverse flye", "face pull", "reverse pec deck"), (M.REAR_DELTS,), (M.UPPER_BACK,)),
    (("upright row",), (M.SIDE_DELTS, M.UPPER_BACK), (M.BICEPS,)),
    (("lateral raise", "side raise"), (M.SIDE_DELTS,), ()),
    (("front raise",), (M.FRONT_DELTS,), ()),
    (("overhead press", "ohp", "shoulder press", "military press", "push press", "arnold press"),
     (M.FRONT_DELTS,), (M.SIDE_DELTS, M.TRICEPS)),
    (("close grip bench",), (M.TRICEPS, M.CHEST), (M.FRONT_DELTS,)),
    (("incline bench", "incline press", "incline dumbbell press", "incline chest press"),
     (M.CHEST, M.FRONT_DELTS), (M.TRICEPS,)),
    (("bench press", "chest press", "floor press", "push up", "pushup"), (M.CHEST,), (M.FRONT_DELTS, M.TRICEPS)),
    (("dip", "dips"), (M.TRICEPS, M.CHEST), (M.FRONT_DELTS,)),
    (("fly", "flye", "flyes", "flies", "pec deck", "crossover"), (M.CHEST,), (M.FRONT_DELTS,)),
    (("pull up", "pullup", "chin up", "chinup", "pulldown", "pull down", "lat pull"), (M.LATS,), (M.BICEPS, M.UPPER_BACK)),
    (("pullover",), (M.LATS,), (M.CHEST,)),
    (("shrug", "shrugs"), (M.UPPER_BACK,), (M.FOREARMS,)),
    (("row", "rows"), (M.UPPER_BACK, M.LATS), (M.BICEPS, M.REAR_DELTS)),
    (("triceps", "tricep", "pushdown", "push down", "skull crusher", "skullcrusher", "kickback", "french press"),
     (M.TRICEPS,), ()),
    (("hammer curl", "reverse curl"), (M.BICEPS, M.FOREARMS), ()),
    (("wrist curl", "farmer", "farmers", "carry", "dead hang"), (M.FOREARMS,), (M.UPPER_BACK,)),
    (("curl", "curls"), (M.BICEPS,), (M.FOREARMS,)),
    (("back extension", "hyperextension", "superman"), (M.LOWER_BACK,), (M.GLUTES, M.HAMSTRINGS)),
    (("crunch", "crunches", "sit up", "situp", "plank", "leg raise", "knee raise", "ab wheel", "rollout",
      "hollow", "pallof", "russian twist", "dead bug"), (M.ABS,), ()),
]  # fmt: skip
_PATTERNS = [(re.compile(r"\b(?:" + "|".join(map(re.escape, phrases)) + r")\b"), p, s) for phrases, p, s in RULES]


def _normal(name: str) -> str:
    return " ".join(name.casefold().replace("-", " ").split())


def suggest(name: str) -> tuple[list[str], list[str]]:
    """Primary and secondary muscles for an exercise called `name`, or two empty lists."""
    normal = _normal(name)
    for pattern, primary, secondary in _PATTERNS:
        if pattern.search(normal):
            return [m.value for m in primary], [m.value for m in secondary]
    return [], []


def set_muscles(exercise: Exercise, primary: Collection[str], secondary: Collection[str]) -> None:
    """Make `exercise` work exactly these muscles. A muscle is primary or secondary, not both."""
    unknown = (set(primary) | set(secondary)) - set(Muscle.values)
    if unknown:
        raise TrainingError(f"Not a muscle group: {', '.join(sorted(unknown))}.")
    if set(primary) & set(secondary):
        raise TrainingError("A muscle is either primary or secondary, not both.")
    role = ExerciseMuscle.Role
    with transaction.atomic():
        exercise.muscles.all().delete()
        ExerciseMuscle.objects.bulk_create(
            [ExerciseMuscle(exercise=exercise, muscle=m, role=role.PRIMARY) for m in primary]
            + [ExerciseMuscle(exercise=exercise, muscle=m, role=role.SECONDARY) for m in secondary]
        )


def describe(roles: dict[str, str]) -> str:
    """'Chest; also front delts, triceps' from {muscle: role}, in the order of `Muscle`."""
    labels = dict(Muscle.choices)
    primary = [labels[m] for m in Muscle.values if roles.get(m) == ExerciseMuscle.Role.PRIMARY]
    secondary = [labels[m] for m in Muscle.values if roles.get(m) == ExerciseMuscle.Role.SECONDARY]
    text = ", ".join(primary)
    if secondary:
        text += ("; also " if text else "also ") + ", ".join(secondary)
    return text[:1].upper() + text[1:]


def apply_suggestion(exercise: Exercise) -> bool:
    """Give a new exercise the muscles its name suggests; False when the name suggests none."""
    primary, secondary = suggest(exercise.name)
    if primary:
        set_muscles(exercise, primary, secondary)
    return bool(primary)


def without_muscles() -> list[Exercise]:
    return list(Exercise.objects.filter(~Exists(ExerciseMuscle.objects.filter(exercise=OuterRef("pk")))))


def fill_suggestions() -> int:
    """Suggested muscles for every exercise that has none; how many got some."""
    with transaction.atomic():
        return sum(apply_suggestion(exercise) for exercise in without_muscles())
