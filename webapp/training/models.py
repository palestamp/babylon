"""Weightlifting: a plan and a log, kept apart.

The plan: a `Program` is a rotation of `Workout`s; a workout is an ordered list of `PlannedExercise`s, each with
its `PlannedSet`s (a type and a reps range, no weight: the weight comes from what you lifted last time).

The log: a `WorkoutSession` is one gym visit. Starting one from a workout copies the workout into it
(`services/sessions.py`), and from then on the two never touch: adding, skipping or swapping an exercise changes
the session only, and editing or deleting the plan leaves past sessions as they were. The links back to the plan
(`WorkoutSession.workout`, `SessionExercise.planned`) only say where a row came from.

Each person has their own plan and log: a `Program` and a `WorkoutSession` belong to a user, and every other row of
them reaches its owner through those two (`Owned.OWNER`); `.objects.of(user)` is how every page looks a row up, so
someone else's is never found. The catalogue (`Exercise`, `ExerciseMuscle`) is shared by everyone.

`Exercise` is what both share: history ("last time", `services/last_time.py`) is kept per exercise, and so are
the muscles it works (`ExerciseMuscle`). The load on a muscle is read from the log through those muscles
(`services/muscle_load.py`), so correcting an exercise's muscles re-colours its history: it fixes the
classification, not what you did.
"""

from typing import ClassVar, NamedTuple, Self

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class SetType(models.TextChoices):
    WARMUP = "warmup", "warm-up"
    WORKING = "working"


class Muscle(models.TextChoices):
    """The muscle groups load and recovery are tracked for. A fixed list: the recovery constants
    (`services/recovery.py`) and the body map's areas (`services/body_map.py`) are keyed by it."""

    # labels are lower case, to read inside a sentence; `capfirst` them at the start of a line
    CHEST = "chest", "chest"
    LATS = "lats", "lats"
    UPPER_BACK = "upper_back", "upper back"
    LOWER_BACK = "lower_back", "lower back"
    FRONT_DELTS = "front_delts", "front delts"
    SIDE_DELTS = "side_delts", "side delts"
    REAR_DELTS = "rear_delts", "rear delts"
    BICEPS = "biceps", "biceps"
    TRICEPS = "triceps", "triceps"
    FOREARMS = "forearms", "forearms"
    ABS = "abs", "abs"
    GLUTES = "glutes", "glutes"
    QUADS = "quads", "quads"
    HAMSTRINGS = "hamstrings", "hamstrings"
    CALVES = "calves", "calves"


MAX_REPS_IN_RESERVE = 4  # stored 4 means "4 or more"


class Owned(models.Model):
    """A row of one person's plan or log. `OWNER` is the lookup from the row to that person."""

    OWNER: ClassVar[str]

    class Meta:
        abstract = True


class OwnedQuerySet[M: Owned](models.QuerySet[M]):
    def of(self, user: AbstractBaseUser | AnonymousUser) -> Self:
        """The rows `user` owns: look rows up through this, so another person's is never found."""
        return self.filter(**{self.model.OWNER: user})


class Load(models.TextChoices):
    """What the kg of a set mean. The first two are of weighted exercises, the others of bodyweight ones (empty or 0 is
    your body alone)."""

    TOTAL = "total", "total weight (barbell, machine)"
    PER_HAND = "per_hand", "weight per hand (dumbbells)"
    ADDED = "added", "bodyweight, plus any added weight"
    ASSISTANCE = "assistance", "bodyweight, minus assistance"


class Exercise(models.Model):
    """A movement in your catalogue ("Back squat"). In use, it is archived rather than deleted."""

    class Kind(models.TextChoices):
        WEIGHTED = "weighted"
        BODYWEIGHT = "bodyweight"  # a set needs no weight; one it has is added to your body's or helps it (`load`)

    name = models.CharField(max_length=100, unique=True)
    kind = models.CharField(max_length=10, choices=Kind, default=Kind.WEIGHTED)
    load = models.CharField(
        max_length=10,
        choices=Load,
        blank=True,
        help_text="What a set's kg mean, from the next session on (each session keeps its own). Empty: not said.",
    )
    note = models.TextField(blank=True)
    archived = models.BooleanField(default=False, help_text="Hidden when choosing exercises; its history stays.")

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def convention(self) -> str:
        """What its kg mean (a `Load`), empty when nobody said."""
        return loading(self.kind, self.load)[1]


def kind_of(load: str) -> Exercise.Kind:
    """The kind of exercise a convention belongs to."""
    return Exercise.Kind.BODYWEIGHT if load in (Load.ADDED, Load.ASSISTANCE) else Exercise.Kind.WEIGHTED


def loading(kind: str, load: str) -> tuple[str, str]:
    """A kind and a load that agree: the load decides, and a bodyweight exercise's is added weight unless said."""
    if load:
        return kind_of(load).value, load
    return kind, Load.ADDED.value if kind == Exercise.Kind.BODYWEIGHT else ""


class ExerciseMuscle(models.Model):
    """A muscle an exercise works: `primary` (a set counts 1 for it) or secondary (a set counts a half)."""

    class Role(models.TextChoices):
        PRIMARY = "primary"
        SECONDARY = "secondary"

    exercise = models.ForeignKey(Exercise, on_delete=models.CASCADE, related_name="muscles")
    muscle = models.CharField(max_length=12, choices=Muscle)
    role = models.CharField(max_length=10, choices=Role, default=Role.PRIMARY)

    class Meta:
        ordering = ["exercise_id", "role", "muscle"]
        constraints = [models.UniqueConstraint(fields=["exercise", "muscle"], name="training_exercise_muscle_unique")]


class Profile(Owned):
    """What training knows about a person besides their plan and log: the body their maps draw
    (`services/body_map.py`), and how long they rest after a set. No row is the default: reading never writes."""

    class Body(models.TextChoices):
        MALE = "male"
        FEMALE = "female"

    OWNER = "user"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="training_profile")
    body = models.CharField(max_length=6, choices=Body, default=Body.MALE)
    rest_seconds = models.PositiveSmallIntegerField(null=True, help_text="The rest timer of a session; empty: off.")

    objects = OwnedQuerySet.as_manager()


class Program(Owned):
    """A rotation of workouts (A, B, C, A, ...). The active one suggests today's workout; each person has at most
    one."""

    OWNER = "user"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="training_programs")
    name = models.CharField(max_length=100)
    active = models.BooleanField(default=False, help_text="The program you are running now.")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-active", "name"]
        # who may open training at all (`webapp.access`); kept on the plan's root like the library's on Book
        permissions = [("open_training", "Can open training")]
        constraints = [
            models.UniqueConstraint(
                fields=["user"], condition=Q(active=True), name="training_one_active_program_per_user"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Workout(Owned):
    """A planned day ("Upper A"): its place in the program's rotation and its exercises."""

    OWNER = "program__user"

    program = models.ForeignKey(Program, on_delete=models.CASCADE, related_name="workouts")
    position = models.PositiveIntegerField(help_text="Place in the rotation; 1 is the first.")
    name = models.CharField(max_length=100)
    note = models.TextField(blank=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["program_id", "position"]
        constraints = [models.UniqueConstraint(fields=["program", "position"], name="training_workout_position_unique")]

    def __str__(self) -> str:
        return self.name


class PlannedExercise(Owned):
    """One exercise of a workout, in order, with its planned sets."""

    OWNER = "workout__program__user"

    workout = models.ForeignKey(Workout, on_delete=models.CASCADE, related_name="exercises")
    position = models.PositiveIntegerField(help_text="1 is the first.")
    exercise = models.ForeignKey(Exercise, on_delete=models.PROTECT, related_name="planned")

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["workout_id", "position"]
        constraints = [
            models.UniqueConstraint(fields=["workout", "position"], name="training_planned_exercise_position_unique")
        ]


class PlannedSet(Owned):
    """One planned set: its type and how many reps (min = max for an exact number). No weight."""

    OWNER = "planned_exercise__workout__program__user"

    planned_exercise = models.ForeignKey(PlannedExercise, on_delete=models.CASCADE, related_name="sets")
    position = models.PositiveIntegerField(help_text="1 is the first.")
    type = models.CharField(max_length=10, choices=SetType, default=SetType.WORKING)
    reps_min = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    reps_max = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["planned_exercise_id", "position"]
        constraints = [
            models.UniqueConstraint(
                fields=["planned_exercise", "position"], name="training_planned_set_position_unique"
            ),
            models.CheckConstraint(
                condition=Q(reps_min__gte=1, reps_max__gte=F("reps_min")), name="training_planned_set_reps_range"
            ),
        ]


class WorkoutSession(Owned):
    """One gym visit, open until `finished_at`. Started from a workout it holds a copy of it; the copy is the
    record, the `workout` link only says where it came from (empty for a free session or a deleted workout). Each
    person has at most one open."""

    OWNER = "user"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="training_sessions")
    workout = models.ForeignKey(Workout, on_delete=models.SET_NULL, null=True, blank=True, related_name="sessions")
    title = models.CharField(max_length=100, blank=True, help_text="The workout's name when it started; empty: free.")
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    note = models.TextField(blank=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(finished_at__isnull=True) | Q(finished_at__gte=F("started_at")),
                name="training_session_finishes_after_start",
            ),
            models.UniqueConstraint(
                fields=["user"], condition=Q(finished_at__isnull=True), name="training_one_open_session_per_user"
            ),
        ]


class SessionExercise(Owned):
    """An exercise of a session: copied from the plan (`planned`) or added in the gym (no `planned`). A swap keeps
    `planned` and changes `exercise`; a skipped one keeps its sets, none of them done."""

    OWNER = "session__user"

    session = models.ForeignKey(WorkoutSession, on_delete=models.CASCADE, related_name="exercises")
    position = models.PositiveIntegerField(help_text="1 is the first.")
    exercise = models.ForeignKey(Exercise, on_delete=models.PROTECT, related_name="session_exercises")
    planned = models.ForeignKey(
        PlannedExercise, on_delete=models.SET_NULL, null=True, blank=True, related_name="session_exercises"
    )
    # the exercise the plan had when the session started: it outlives the plan row. None: added in the gym, or unknown
    original = models.ForeignKey(
        Exercise, on_delete=models.PROTECT, null=True, blank=True, related_name="planned_in_sessions"
    )
    skipped = models.BooleanField(default=False)
    # what the kg of its sets mean: the exercise's when it was started, so that a later change leaves the log alone
    load = models.CharField(max_length=10, choices=Load, blank=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["session_id", "position"]
        constraints = [
            models.UniqueConstraint(fields=["session", "position"], name="training_session_exercise_position_unique")
        ]

    @property
    def convention(self) -> str:
        """What the kg of its sets mean (a `Load`), empty when nobody said."""
        return self.load or loading(self.exercise.kind, "")[1]


class SessionSet(Owned):
    """A set of a session. A planned one starts with a copy of its reps target and nothing done; `done_at` marks
    it done, and only then are `reps` and `weight` what you did. A set added in the gym has no target."""

    OWNER = "session_exercise__session__user"

    session_exercise = models.ForeignKey(SessionExercise, on_delete=models.CASCADE, related_name="sets")
    position = models.PositiveIntegerField(help_text="1 is the first.")
    type = models.CharField(max_length=10, choices=SetType, default=SetType.WORKING)
    target_reps_min = models.PositiveSmallIntegerField(null=True, blank=True)
    target_reps_max = models.PositiveSmallIntegerField(null=True, blank=True)
    reps = models.PositiveSmallIntegerField(null=True, blank=True)
    weight = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="kg, of the session exercise's `load`. For a bodyweight exercise empty is none.",
    )
    done_at = models.DateTimeField(null=True, blank=True)
    reps_in_reserve = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="How many more reps you had in you: 0 is failure, 4 is 4 or more. Optional."
    )

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["session_exercise_id", "position"]
        constraints = [
            models.UniqueConstraint(
                fields=["session_exercise", "position"], name="training_session_set_position_unique"
            ),
            models.CheckConstraint(
                condition=Q(target_reps_min__isnull=True, target_reps_max__isnull=True)
                | Q(  # both set: a comparison with NULL would let a half-set target through
                    target_reps_min__isnull=False,
                    target_reps_max__isnull=False,
                    target_reps_min__gte=1,
                    target_reps_max__gte=F("target_reps_min"),
                ),
                name="training_session_set_target_range",
            ),
            models.CheckConstraint(
                condition=Q(done_at__isnull=True) | Q(reps__isnull=False), name="training_session_set_done_has_reps"
            ),
            models.CheckConstraint(
                condition=Q(weight__isnull=True) | Q(weight__gte=0), name="training_session_set_weight_not_negative"
            ),
            models.CheckConstraint(
                condition=Q(reps_in_reserve__isnull=True) | Q(reps_in_reserve__lte=MAX_REPS_IN_RESERVE),
                name="training_session_set_reps_in_reserve_range",
            ),
        ]


class MealKey(Owned):
    """One revocable, write-only Shortcuts credential per person."""

    OWNER = "user"
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, unique=True)
    estimate = models.BooleanField(default=False)
    objects = OwnedQuerySet.as_manager()


class Numbers(NamedTuple):
    """What a meal adds to its day; None: unknown, which isn't 0."""

    kcal: int | None
    protein: int | None
    carbs: int | None
    fat: int | None


class Meal(Owned):
    """Something eaten. `logged` is when it was recorded, `eaten` when it was eaten: the same, unless the note says
    otherwise (read by the AI) or the person sets it, which `eaten_by_hand` remembers so that no estimate moves it."""

    class Source(models.TextChoices):
        """Where numbers come from (empty: there are none): `source` is of `kcal` and `protein`, which come together;
        carbs and fat are optional, so each has its own. `STALE` ones were estimated from a note or
        photo that has changed since: shown, but not counted until kept or estimated again."""

        HAND = "hand", "by hand"
        ESTIMATE = "estimate", "estimated"
        STALE = "stale", "out of date"

    OWNER = "user"
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    event = models.UUIDField()
    logged = models.DateTimeField(auto_now_add=True)
    eaten = models.DateTimeField(default=timezone.now)
    eaten_by_hand = models.BooleanField(default=False)
    note = models.CharField(max_length=1500, blank=True)  # in the person's own words, typed or spoken
    title = models.CharField(
        max_length=120, blank=True
    )  # the AI's name for it, of this note and photo; empty: none yet
    jpeg = models.BinaryField(default=bytes)
    recording = models.BinaryField(default=bytes)  # a spoken note, until it is written into `note`
    kcal = models.PositiveIntegerField(null=True)
    protein = models.PositiveIntegerField(null=True)
    status = models.CharField(max_length=16, default="saved")
    source = models.CharField(max_length=8, choices=Source, blank=True)  # apart from `status`, which a request changes
    carbs = models.PositiveIntegerField(null=True)
    carbs_source = models.CharField(max_length=8, choices=Source, blank=True)
    fat = models.PositiveIntegerField(null=True)
    fat_source = models.CharField(max_length=8, choices=Source, blank=True)
    asked = models.DateTimeField(null=True)  # the latest estimate's `requested_at`: only its result counts
    assumptions = models.CharField(max_length=600, blank=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "event"], name="training_unique_meal_event")]
        indexes = [models.Index(fields=["user", "eaten"]), models.Index(fields=["user", "logged"])]

    @property
    def counted(self) -> Numbers:
        """The numbers that count: not those out of date."""
        stale = self.Source.STALE
        kcal, protein = (None, None) if self.source == stale else (self.kcal, self.protein)
        return Numbers(
            kcal,
            protein,
            None if self.carbs_source == stale else self.carbs,
            None if self.fat_source == stale else self.fat,
        )


class MealEstimate(Owned):
    """One request for an AI estimate and what it cost, kept when its meal or person is deleted. It counts towards the
    person's daily limit from the moment it is made. Tokens stay empty when the provider reported none."""

    OWNER = "user"
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    meal = models.ForeignKey(Meal, null=True, on_delete=models.SET_NULL, related_name="estimates")
    requested_at = models.DateTimeField()
    outcome = models.CharField(max_length=16, default="waiting")
    model = models.CharField(max_length=100, blank=True)
    input_tokens = models.PositiveIntegerField(null=True)
    output_tokens = models.PositiveIntegerField(null=True)
    speech_seconds = models.FloatField(null=True)  # of the recording that was turned into text
    cost = models.DecimalField("cost, $", max_digits=10, decimal_places=6, null=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        indexes = [models.Index(fields=["user", "requested_at"])]


class CheckIn(Owned):
    """What a person's body measured on one day: a weight, tape measurements, photos, a note; any of them."""

    OWNER = "user"
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    day = models.DateField()
    weight = models.DecimalField(max_digits=5, decimal_places=2, null=True, help_text="kg")
    note = models.CharField(max_length=500, blank=True)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["-day"]
        constraints = [models.UniqueConstraint(fields=["user", "day"], name="training_one_check_in_a_day")]


class CheckInMeasure(Owned):
    class Part(models.TextChoices):
        NECK = "neck", "neck"
        SHOULDERS = "shoulders", "shoulders"
        CHEST = "chest", "chest"
        WAIST = "waist", "waist"
        HIPS = "hips", "hips"
        LEFT_ARM = "left_arm", "left arm"
        RIGHT_ARM = "right_arm", "right arm"
        LEFT_THIGH = "left_thigh", "left thigh"
        RIGHT_THIGH = "right_thigh", "right thigh"
        LEFT_CALF = "left_calf", "left calf"
        RIGHT_CALF = "right_calf", "right calf"

    OWNER = "check_in__user"
    check_in = models.ForeignKey(CheckIn, on_delete=models.CASCADE, related_name="measures")
    part = models.CharField(max_length=12, choices=Part)
    cm = models.DecimalField(max_digits=5, decimal_places=2)

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["check_in", "part"], name="training_check_in_part_unique")]


class CheckInPhoto(Owned):
    """A photo of oneself, kept until its person deletes it (a meal's goes after a while): progress needs old ones."""

    class View(models.TextChoices):
        FRONT = "front", "front"
        SIDE = "side", "side"
        BACK = "back", "back"

    OWNER = "check_in__user"
    check_in = models.ForeignKey(CheckIn, on_delete=models.CASCADE, related_name="photos")
    view = models.CharField(max_length=5, choices=View)
    jpeg = models.BinaryField()

    objects = OwnedQuerySet.as_manager()

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["check_in", "view"], name="training_check_in_view_unique")]
