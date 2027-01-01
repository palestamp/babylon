"""Safari uses login + CSRF. Shortcuts accepts only a dedicated write-only secret."""

import hashlib
import secrets
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models.functions import Length
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from webapp.access import can_open

from ..models import Meal, MealKey
from ..photos import PhotoField
from ..recordings import RecordingField
from ..services import meals as diary
from .common import lifter


class PhotoForm(forms.Form):
    """A note, a photo or both."""

    note = forms.CharField(max_length=1500, required=False)
    photo = PhotoField()


class Capture(PhotoForm):
    event = forms.UUIDField(required=False)

    def clean(self) -> None:
        if not self.errors and not any(self.cleaned_data.get(name) for name in ("photo", "note", "audio")):
            raise forms.ValidationError("Add a photo or note.")

    def fields_of_a_new_meal(self) -> dict[str, Any]:
        return {"jpeg": self.cleaned_data["photo"], "note": self.cleaned_data["note"]}

    def record(self, user: User, estimate: bool) -> tuple[bool, str]:
        """Save the meal, whatever becomes of its estimate; whether it is new, and what to tell the person."""
        fields = self.cleaned_data
        with transaction.atomic():
            meal, created = Meal.objects.of(user).get_or_create(
                user=user,
                event=fields["event"] or uuid4(),
                defaults=self.fields_of_a_new_meal(),
            )
            if not created:
                return False, "Already saved."
            if not (estimate and settings.OPENAI_API_KEY):
                return True, "Saved."
            try:
                diary.request_estimate(meal)
            except diary.LimitReached as limit:
                meal.assumptions = str(limit)
                meal.save(update_fields=["assumptions"])
                return True, f"Saved without an estimate. {limit}"
        return True, "Saved. Estimating calories and protein."


class PhoneCapture(Capture):
    """What Shortcuts sends: the note may be spoken."""

    audio = RecordingField()

    def fields_of_a_new_meal(self) -> dict[str, Any]:
        return {**super().fields_of_a_new_meal(), "recording": self.cleaned_data["audio"]}


def check_numbers(form: forms.Form) -> None:
    """Calories and protein come together; what is missing is said at the field to fill in."""
    if {"kcal", "protein"} & form.errors.keys():
        return
    missing = [name for name in ("kcal", "protein") if form.cleaned_data[name] is None]
    if len(missing) == 1:
        form.add_error(missing[0], "Enter both kcal and protein, or neither.")


def check_eaten(form: forms.Form) -> None:
    if "eaten" in form.errors:
        return
    eaten = form.cleaned_data["eaten"]
    if eaten is None or eaten > timezone.now() + timedelta(minutes=5):
        form.add_error("eaten", "Enter when it was eaten, not in the future.")


def start_at_the_error(form: forms.Form) -> None:
    """A refused form, shown again, has the focus where the first thing to put right is."""
    for name in form.fields:
        if name in form.errors:
            form.fields[name].widget.attrs["autofocus"] = True
            return


def when_field(label: str) -> forms.DateTimeField:
    widget = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")
    return forms.DateTimeField(label=label, required=False, widget=widget)


def kcal_field() -> forms.IntegerField:
    return forms.IntegerField(label="kcal", min_value=0, max_value=20000, required=False)


def protein_field() -> forms.IntegerField:
    return forms.IntegerField(label="Protein (g)", min_value=0, max_value=1000, required=False)


def carbs_field() -> forms.IntegerField:
    return forms.IntegerField(label="Carbs (g), optional", min_value=0, max_value=1000, required=False)


def fat_field() -> forms.IntegerField:
    return forms.IntegerField(label="Fat (g), optional", min_value=0, max_value=1000, required=False)


OPTIONAL = ("carbs", "fat")  # each entered, estimated and out of date on its own, unlike kcal and protein


def by_hand(value: int | None) -> str:
    """The source of a number as it was typed; an emptied one has none, so an estimate may fill it."""
    return "" if value is None else Meal.Source.HAND


class Add(Capture):
    """The page's way to log a meal, on any day: the time and the numbers may be given at once. Whatever is wrong is said
    together, each at its field."""

    estimate = forms.BooleanField(label="Estimate with AI", required=False, initial=True)
    eaten = when_field("Eaten")
    kcal = kcal_field()
    protein = protein_field()
    carbs = carbs_field()
    fat = fat_field()

    def __init__(self, data: Any = None, files: Any = None, *, day: date) -> None:
        super().__init__(data, files, auto_id="add-%s", label_suffix="")
        self.day = day
        asks = "What did you eat, and when?" if settings.OPENAI_API_KEY else "What did you eat?"
        self.fields["note"].widget = forms.Textarea(
            attrs={"rows": 1, "maxlength": 1500, "aria-label": "What you ate", "placeholder": asks}
        )
        for name in ("note", "eaten", "kcal", "protein", *OPTIONAL):
            self.fields[name].widget.attrs["class"] = "form-control"

    def clean(self) -> None:
        fields = self.cleaned_data
        if not {"note", "photo"} & self.errors.keys() and not (fields["note"] or fields["photo"]):
            self.add_error("note", "Add a photo or note.")
        check_numbers(self)
        if fields.get("eaten") is not None:
            check_eaten(self)
        elif "eaten" not in self.errors and self.day != timezone.localdate():
            self.add_error("eaten", "Say when it was eaten: an earlier day needs a time.")

    @property
    def has_numbers(self) -> bool:
        """Whether there is nothing left to estimate (carbs or fat alone don't replace an estimate)."""
        return self.cleaned_data["kcal"] is not None

    @property
    def wants_estimate(self) -> bool:
        """Typed numbers are never sent, whatever was ticked."""
        return self.cleaned_data.get("estimate", False) and not self.has_numbers

    @property
    def eaten_on(self) -> date:
        eaten = self.cleaned_data["eaten"]
        return timezone.localdate(eaten) if eaten else timezone.localdate()

    def fields_of_a_new_meal(self) -> dict[str, Any]:
        fields, extra = self.cleaned_data, super().fields_of_a_new_meal()
        if fields["eaten"] is not None:
            extra |= {"eaten": fields["eaten"], "eaten_by_hand": True}
        if self.has_numbers:
            extra |= {"kcal": fields["kcal"], "protein": fields["protein"]}
            extra |= {"status": "manual", "source": Meal.Source.HAND}
        for name in OPTIONAL:
            extra |= {name: fields[name], f"{name}_source": by_hand(fields[name])}
        return extra


def named_by_ai(meal: Meal) -> list[str]:
    """What the AI saw ("Apple ≈ 180 g") and its comment, for a meal logged without a word and never given a title."""
    return [] if meal.note or meal.title or meal.status != "estimated" else meal.assumptions.split(". ", 1)


def draft_note(meal: Meal) -> str:
    """What a repeat of the meal is called: empty if nobody ever said what it was."""
    return meal.note or meal.title or (named_by_ai(meal) or [""])[0].rstrip(".")


REPEATABLE = 10  # recent meals offered
LOOKED_AT = 60  # the latest meals, among which the same one is offered once


def same_name(name: str) -> str:
    return " ".join(name.split()).casefold()


def repeatable(user: User, shown: Collection[str]) -> list[tuple[Meal, str]]:
    """The person's latest different meals, each with its name, without those of the names `shown` already."""
    found: dict[str, tuple[Meal, str]] = {}
    left_out = {same_name(name) for name in shown}
    for meal in Meal.objects.of(user).defer("jpeg", "recording").order_by("-eaten", "-pk")[:LOOKED_AT]:
        name = meal.title or draft_note(meal)
        if name and same_name(name) not in left_out:
            found.setdefault(same_name(name), (meal, name))
    return list(found.values())[:REPEATABLE]


class Repeat(Add):
    """A new meal that starts as a copy of an earlier one (`source`; None: it is gone, or isn't the person's), without its
    photo, and never sent for an estimate. Numbers left as they were copied keep where they came from: like an edited
    meal's, estimated ones are out of date once the description or the photo is another."""

    def __init__(self, data: Any = None, files: Any = None, *, day: date, source: Meal | None) -> None:
        super().__init__(data, files, day=day)
        del self.fields["estimate"]
        self.source = source
        if source is None:
            return
        self.initial = {"note": draft_note(source), **source.counted._asdict()}
        now = timezone.localtime()
        same_time = datetime.combine(day, timezone.localtime(source.eaten).time())
        self.initial["eaten"] = (now if day == now.date() else same_time).replace(second=0, microsecond=0)

    @property
    def _same_meal(self) -> bool:
        return self.cleaned_data["note"] == self.initial.get("note") and not self.cleaned_data["photo"]

    def _origin(self, copied: str, *names: str) -> str:
        """Where these numbers come from; `copied` says it of the source's."""
        fields = self.cleaned_data
        if fields[names[0]] is None:
            return ""
        if self.source is None or copied != Meal.Source.ESTIMATE:
            return Meal.Source.HAND
        if any(fields[name] != self.initial[name] for name in names):
            return Meal.Source.HAND
        return Meal.Source.ESTIMATE if self._same_meal else Meal.Source.STALE

    def fields_of_a_new_meal(self) -> dict[str, Any]:
        extra, source = super().fields_of_a_new_meal(), self.source
        origin = self._origin(source.source if source else "", "kcal", "protein")
        status = {Meal.Source.HAND.value: "manual", Meal.Source.ESTIMATE.value: "estimated"}.get(origin, "saved")
        extra |= {"source": origin, "status": status}
        if source and self._same_meal:
            extra["title"] = source.title
        if source and origin == Meal.Source.ESTIMATE:
            extra["assumptions"] = source.assumptions
        for name in OPTIONAL:
            extra[f"{name}_source"] = self._origin(getattr(source, f"{name}_source", ""), name)
        return extra


class Edit(PhotoForm):
    """Everything about a meal. The page may be older than the meal (an estimate arrives while it is being edited), so
    each field carries what it showed and only what the person changed is saved."""

    eaten = when_field("Eaten")
    kcal = kcal_field()
    protein = protein_field()
    carbs = carbs_field()
    fat = fat_field()
    remove_photo = forms.BooleanField(required=False)
    estimate = forms.BooleanField(label="Estimate with AI", required=False)  # once the changes are saved

    def __init__(self, data: Any = None, files: Any = None, *, meal: Meal) -> None:
        self.meal = meal
        initial = {
            "note": meal.note,
            "eaten": meal.eaten.replace(second=0, microsecond=0),
            "kcal": meal.kcal,
            "protein": meal.protein,
            "carbs": meal.carbs,
            "fat": meal.fat,
        }
        super().__init__(data, files, initial=initial, auto_id=f"meal-{meal.pk}-%s", label_suffix="")
        for name in initial:
            self.fields[name].show_hidden_initial = True
        self.fields["note"].widget = forms.Textarea(attrs={"rows": 1, "maxlength": 1500})
        for name in initial:
            self.fields[name].widget.attrs["class"] = "form-control"

    def clean(self) -> None:
        fields, changed = self.cleaned_data, self.changed_data
        if {"kcal", "protein"} & set(changed):
            check_numbers(self)
        if "eaten" in changed:
            check_eaten(self)
        if {"note", "photo"} & self.errors.keys():
            return
        if not fields["remove_photo"] and "note" not in changed:
            return  # what it has stays: an old meal may have neither, once its photo is deleted
        note = fields["note"] if "note" in changed else self.meal.note
        photo = fields["photo"] or (self.meal.jpeg and not fields["remove_photo"])
        if not note and not photo and not self.meal.recording:
            self.add_error("note", "Keep a photo or a note.")

    def save(self) -> None:
        """Save what was changed, on the meal as it is now. A new note or photo is another meal to an estimate: one on
        its way is dropped, and numbers that came from one are out of date. What the meal has already is no change: a
        form sent twice must not drop the estimate that its first time asked for."""
        fields, changed = self.cleaned_data, set(self.changed_data)
        with transaction.atomic():  # (an estimate may arrive: it sees all of this or none)
            meal = self.meal
            meal.refresh_from_db()
            saved: set[str] = set()
            if fields["note"] == meal.note:
                changed.discard("note")
            typed = meal.source in ("", Meal.Source.HAND)
            if typed and (fields["kcal"], fields["protein"]) == (meal.kcal, meal.protein):
                changed -= {"kcal", "protein"}
            new_photo = bool(fields["photo"]) and fields["photo"] != bytes(meal.jpeg)
            photo = new_photo or bool(fields["remove_photo"] and not fields["photo"] and meal.jpeg)
            if "note" in changed:
                meal.note = fields["note"]
                saved.add("note")
                if meal.note:  # what was typed is said instead of a recording that isn't text yet
                    meal.recording = b""
                    saved.add("recording")
            if photo:
                meal.jpeg = fields["photo"]
                saved.add("jpeg")
            if "note" in changed or photo:
                meal.title = ""
                saved.add("title")
                if meal.status == "pending":
                    meal.status, meal.asked = ("manual" if meal.source == Meal.Source.HAND else "saved"), None
                    saved |= {"status", "asked"}
                if meal.source != Meal.Source.HAND:
                    meal.assumptions = ""
                    saved.add("assumptions")
                    if meal.source == Meal.Source.ESTIMATE:
                        meal.source, meal.status = Meal.Source.STALE, "saved"
                        saved |= {"source", "status"}
                for name in OPTIONAL:
                    if getattr(meal, f"{name}_source") == Meal.Source.ESTIMATE:
                        setattr(meal, f"{name}_source", Meal.Source.STALE)
                        saved.add(f"{name}_source")
            if "eaten" in changed:
                meal.eaten, meal.eaten_by_hand = fields["eaten"], True
                saved |= {"eaten", "eaten_by_hand"}
            if {"kcal", "protein"} & changed:
                meal.kcal, meal.protein, meal.assumptions = fields["kcal"], fields["protein"], ""
                if meal.kcal is None:
                    meal.status, meal.source = "saved", ""
                else:
                    meal.status, meal.source = "manual", Meal.Source.HAND
                saved |= {"kcal", "protein", "assumptions", "status", "source"}
            for name in OPTIONAL:  # on their own: an estimate on its way goes on, and leaves these alone
                if name in changed:
                    setattr(meal, name, fields[name])
                    setattr(meal, f"{name}_source", by_hand(fields[name]))
                    saved |= {name, f"{name}_source"}
            if saved:
                meal.save(update_fields=saved)


def keep_numbers(meal: Meal) -> None:
    """Count out-of-date numbers after all, as the person's own."""
    stale, hand = Meal.Source.STALE, Meal.Source.HAND
    with transaction.atomic():
        Meal.objects.filter(pk=meal.pk, source=stale).update(source=hand, status="manual")
        for name in OPTIONAL:
            Meal.objects.filter(pk=meal.pk, **{f"{name}_source": stale}).update(**{f"{name}_source": hand})


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def refuse(why: str, status: int) -> JsonResponse:
    """`message` is what the shortcut speaks, whatever happened."""
    return JsonResponse({"error": why, "message": why}, status=status)


@login_not_required
@csrf_exempt
@require_POST
def capture(request: HttpRequest) -> JsonResponse:
    header = request.headers.get("Authorization", "")
    secret = header.removeprefix("Bearer ")
    if not secret.startswith("meal_") or secret == header:
        return refuse("Meal key required.", 401)
    key = MealKey.objects.select_related("user").filter(digest=digest(secret)).first()
    if key is None or not key.user.is_active or not can_open(key.user, "training"):
        return refuse("Invalid or revoked meal key.", 401)
    form = PhoneCapture(request.POST, request.FILES)
    if not form.is_valid():
        return refuse(str(list(form.errors.values())[0][0]), 400)
    if form.cleaned_data["audio"] and not settings.OPENAI_API_KEY:
        return refuse("Not saved. Recordings need the AI, which is switched off here.", 400)
    if form.cleaned_data["audio"] and not key.estimate:
        return refuse("Not saved. Recordings need a key with estimates switched on.", 400)
    created, message = form.record(key.user, key.estimate)
    return JsonResponse({"saved": True, "created": created, "message": message}, status=201 if created else 200)


def day_asked(asked: str) -> date:
    """The day `asked` for, or today if it is no day of the past."""
    today = timezone.localdate()
    try:
        day = parse_date(asked) or today
    except ValueError:
        return today
    return day if day.year >= 1900 and day <= today else today


def page(
    request: HttpRequest,
    day: date,
    *,
    add: Add | None = None,
    edit: Edit | None = None,
    secret: str = "",
    status: int = 200,
) -> HttpResponse:
    """The diary's day. `add` and `edit` are forms that were refused, shown again with why."""
    user = lifter(request)
    add = add or Add(day=day)
    for refused in (add, edit):
        if refused is not None:
            start_at_the_error(refused)
    shown = day_context(user, day, edit=edit, opened=request.GET.get("edit", ""))
    context = {
        "secret": secret,
        "key": MealKey.objects.of(user).first(),
        "capture_url": request.build_absolute_uri(reverse("training:meal_capture")),
        "ai": bool(settings.OPENAI_API_KEY),
        "event": (add.data.get("event") if add else None) or uuid4(),
        "add": add,
        "repeating": isinstance(add, Repeat),
        "repeat": request.POST.get("repeat") or request.GET.get("repeat", ""),
        "now": timezone.localtime(),
        "repeatable": repeatable(user, [row.title for row in shown["rows"]]),
        **shown,
    }
    return render(request, "training/meals.html", context, status=status)


def source_of(user: User, event: str) -> Meal | None:
    """The meal of the person's to repeat; None if there is none."""
    try:
        return Meal.objects.of(user).defer("jpeg", "recording").filter(event=UUID(event)).first()
    except ValueError:
        return None


@never_cache
@require_http_methods(["GET", "POST"])
def meals(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    day = day_asked(request.GET.get("day", ""))
    secret = ""
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "issue":
            estimate = bool(settings.OPENAI_API_KEY and request.POST.get("estimate"))
            secret = "meal_" + secrets.token_urlsafe(32)
            MealKey.objects.update_or_create(user=user, defaults={"digest": digest(secret), "estimate": estimate})
        elif action == "revoke":
            MealKey.objects.of(user).delete()
            return redirect("training:meals")
        elif action == "add":
            form = Add(request.POST, request.FILES, day=day)
            if "repeat" in request.POST:
                form = Repeat(request.POST, request.FILES, day=day, source=source_of(user, request.POST["repeat"]))
            if not form.is_valid():
                return page(request, day, add=form)
            form.record(user, form.wants_estimate)
            return redirect("training:meals") if form.eaten_on == timezone.localdate() else to_day(form.eaten_on)
        else:
            return HttpResponse(status=400)
    elif "repeat" in request.GET:
        source = source_of(user, request.GET["repeat"])
        if source is None:
            raise Http404
        return page(request, day, add=Repeat(day=day, source=source))
    return page(request, day, secret=secret)


@dataclass(frozen=True)
class Row:
    """A meal as the day lists it."""

    meal: Meal
    edit: Edit
    waiting: bool
    has_photo: bool
    has_recording: bool = False  # not turned into text yet
    opened: bool = False  # with its edit form open

    @property
    def stale(self) -> str:
        """The out-of-date numbers, as text; empty if there are none."""
        meal, parts = self.meal, []
        if meal.source == Meal.Source.STALE:
            parts.append(f"{meal.kcal} kcal · {meal.protein} g protein")
        old = [name for name in OPTIONAL if getattr(meal, f"{name}_source") == Meal.Source.STALE]
        parts += [f"{getattr(meal, name)} g {name}" for name in old]
        return " · ".join(parts)

    @property
    def counted(self) -> bool:
        return self.meal.counted.kcal is not None

    @property
    def settled(self) -> bool:
        """Nothing is missing or out of date, so a new estimate is a choice of the menu, not the thing to do next."""
        return self.counted and not self.stale

    @property
    def optional(self) -> str:
        """The carbs and fat that count, as text; what is unknown isn't mentioned."""
        counted = self.meal.counted
        known = [(name, getattr(counted, name)) for name in OPTIONAL]
        return " · ".join(f"{grams} g {name}" for name, grams in known if grams is not None)

    @property
    def _named_by_ai(self) -> list[str]:
        return named_by_ai(self.meal)

    @property
    def can_estimate(self) -> bool:
        """Whether there is anything to send (an old photo is deleted) and no estimate is on its way."""
        return not self.waiting and bool(self.meal.note or self.has_photo or self.has_recording)

    @property
    def title(self) -> str:
        kind = "Recording" if self.has_recording else "Photo" if self.has_photo else "Meal"
        return self.meal.title or self.meal.note or (self._named_by_ai or [kind])[0].rstrip(".")

    @property
    def note(self) -> str:
        """The person's own words, unless they are the title already."""
        return self.meal.note if self.meal.note != self.title else ""

    @property
    def detail(self) -> str:
        return " ".join(self._named_by_ai[1:]) if self._named_by_ai else self.meal.assumptions


def day_context(user: User, day: date, *, edit: Edit | None = None, opened: str = "") -> dict[str, Any]:
    """The meals eaten on `day`. `edit` is a refused form of one of them, `opened` the pk of one to show in full."""
    now, today = timezone.now(), timezone.localdate()
    start, end = diary.day_start(day), diary.day_start(day + timedelta(days=1))
    mine = Meal.objects.of(user).defer("jpeg", "recording")
    eaten = mine.filter(eaten__gte=start, eaten__lt=end)  # ranges, not dates: the index on (user, eaten) does it
    rows = list(eaten.order_by("-eaten"))
    sizes = eaten.values_list("pk", Length("jpeg"), Length("recording"))  # known without reading the files
    has = {pk: (bool(photo), bool(recording)) for pk, photo, recording in sizes}
    listed = [
        Row(
            meal,
            edit if edit and edit.meal.pk == meal.pk else Edit(meal=meal),
            diary.is_waiting(meal, now),
            *has.get(meal.pk, (False, False)),
            opened=str(meal.pk) == opened or bool(edit and edit.meal.pk == meal.pk),
        )
        for meal in rows
    ]
    counted = [row.meal for row in listed if row.counted]
    missing = [row.meal for row in listed if not row.counted]
    logged = mine.filter(logged__gte=start, logged__lt=end)
    known = {
        name: [grams for row in listed if (grams := getattr(row.meal.counted, name)) is not None] for name in OPTIONAL
    }
    return {
        "rows": listed,
        "elsewhere": logged.exclude(eaten__gte=start, eaten__lt=end).order_by("-logged"),
        "day": day,
        "today": today,
        "previous": day - timedelta(days=1),
        "following": day + timedelta(days=1),
        "kcal": sum(meal.kcal or 0 for meal in counted),
        "protein": sum(meal.protein or 0 for meal in counted),
        "optional": " · ".join(
            f"{sum(grams)} g {name}" + (f" ({len(grams)} of {len(listed)} meals)" if len(grams) < len(listed) else "")
            for name, grams in known.items()
            if grams
        ),
        "waiting": any(row.waiting for row in listed),
        "missing": len(missing),
        "first_missing": missing[-1] if missing else None,  # the earliest of them
    }


@never_cache
@require_GET
def photo(request: HttpRequest, event: UUID) -> HttpResponse:
    row = get_object_or_404(Meal.objects.of(lifter(request)).exclude(jpeg=b""), event=event)
    return HttpResponse(bytes(row.jpeg), content_type="image/jpeg")


def to_day(day: date) -> HttpResponse:
    return redirect(reverse("training:meals", query={"day": day.isoformat()}))


@require_POST
def correct(request: HttpRequest, event: UUID) -> HttpResponse:
    """Save what was changed, and only when asked to (the form's `estimate`, or a button's action of that name) send it to
    the AI; `keep` counts old numbers."""
    row = get_object_or_404(Meal.objects.of(lifter(request)).select_related("user"), event=event)
    action = request.POST.get("action")
    if action == "delete":
        row.delete()
        return to_day(timezone.localdate(row.eaten))
    if action == "keep":
        keep_numbers(row)
        return to_day(timezone.localdate(row.eaten))
    estimate = action == "estimate" or bool(request.POST.get("estimate"))
    if estimate and not settings.OPENAI_API_KEY:
        return HttpResponse("AI estimates are unavailable.", status=503)
    day = timezone.localdate(row.eaten)
    form = Edit(request.POST, request.FILES, meal=row)
    if form.is_valid() and estimate:
        fields = form.cleaned_data
        if not (fields["note"] or row.note or fields["photo"] or row.jpeg or row.recording):
            form.add_error("note", "Add a note or a photo to estimate from.")
    if not form.is_valid():
        return page(request, day, edit=form, status=400)
    form.save()
    if estimate:
        try:
            diary.request_estimate(row)
        except diary.LimitReached as limit:
            messages.warning(request, str(limit))
    return to_day(timezone.localdate(row.eaten))
