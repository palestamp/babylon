"""What you did last time, shown next to each set of a session (the plan has no weight). Computed, never stored."""

from collections import defaultdict

from django.db.models import Exists, OuterRef, Subquery

from ..models import SessionExercise, SessionSet, WorkoutSession


def last_sets(session: WorkoutSession) -> dict[int, SessionSet]:
    """For each set of `session` (by pk), the set you did last time, if there is one.

    Last time is the latest earlier finished session of yours (the session's owner) in which you did (at least one set of) the same exercise, with its kg meaning the same (`load`),
    preferring one where it came from the same planned exercise: heavy squats in one workout don't suggest the
    weight of light squats in another. A swapped exercise matches on what you did, not on the slot. In that
    session, the n-th set of a type matches the n-th done set of the same type, so an extra warm-up last time
    doesn't shift the working sets. Three queries, however long the history."""
    earlier = (
        SessionExercise.objects.filter(
            exercise_id=OuterRef("exercise_id"),
            load=OuterRef("load"),  # 20 kg per hand says nothing about a total
            session__user_id=session.user_id,  # the catalogue is shared, the history is not
            session__finished_at__isnull=False,
            session__started_at__lt=session.started_at,
        )
        .filter(Exists(SessionSet.objects.filter(session_exercise=OuterRef("pk"), done_at__isnull=False)))
        .order_by("-session__started_at", "-pk")
    )
    sources: dict[int, int] = {}
    for pk, same_slot, anywhere in session.exercises.annotate(
        same_slot=Subquery(earlier.filter(planned_id=OuterRef("planned_id")).values("pk")[:1]),
        anywhere=Subquery(earlier.values("pk")[:1]),
    ).values_list("pk", "same_slot", "anywhere"):
        source = same_slot or anywhere
        if source is not None:
            sources[pk] = source

    done: dict[tuple[int, str], list[SessionSet]] = defaultdict(list)
    for previous in SessionSet.objects.filter(session_exercise_id__in=set(sources.values()), done_at__isnull=False):
        done[previous.session_exercise_id, previous.type].append(previous)

    found: dict[int, SessionSet] = {}
    seen: dict[tuple[int, str], int] = defaultdict(int)
    for pk, exercise_pk, set_type in SessionSet.objects.filter(session_exercise__session=session).values_list(
        "pk", "session_exercise_id", "type"
    ):
        ordinal = seen[exercise_pk, set_type]
        seen[exercise_pk, set_type] += 1
        source = sources.get(exercise_pk)
        candidates = done[source, set_type] if source is not None else []
        if ordinal < len(candidates):
            found[pk] = candidates[ordinal]
    return found
