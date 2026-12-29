"""Safari uses login + CSRF. Shortcuts accepts only a dedicated write-only secret."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import date, timedelta
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.models import User
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from webapp.access import can_open

from ..models import Meal, MealKey
from ..services import meals as diary
from .common import lifter

register_heif_opener()  # an iPhone's own format: Pillow opens it as "HEIF"

MAX_PHOTO_MB = 25
MAX_PHOTO_PIXELS = 50_000_000  # an iPhone takes 24 MP by default and 48 MP at most


class PhotoForm(forms.Form):
    """A note, a photo or both; the photo is cleaned to a small JPEG without metadata."""

    note = forms.CharField(max_length=1500, required=False)
    photo = forms.FileField(required=False)

    def clean_photo(self) -> bytes:
        upload: UploadedFile[bytes] | None = self.cleaned_data["photo"]
        if not upload:
            return b""
        if upload.size is None or upload.size > MAX_PHOTO_MB * 1024 * 1024:
            raise forms.ValidationError(f"Limit photos to {MAX_PHOTO_MB} MB.")
        try:
            with Image.open(upload, formats=["JPEG", "PNG", "HEIF"]) as source:
                if source.width * source.height > MAX_PHOTO_PIXELS:
                    raise forms.ValidationError(f"Resize the photo to {MAX_PHOTO_PIXELS // 1_000_000} MP or less.")
                source.thumbnail((1024, 1024))
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.info.clear()
                out = BytesIO()
                image.save(out, format="JPEG", quality=82)
                return out.getvalue()
        except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, RuntimeError) as exc:
            raise forms.ValidationError("Use a JPEG, PNG or HEIC photo.") from exc


class Capture(PhotoForm):
    event = forms.UUIDField(required=False)

    def clean(self) -> None:
        if not self.errors and not self.cleaned_data.get("photo") and not self.cleaned_data.get("note"):
            raise forms.ValidationError("Add a photo or note.")

    def record(self, user: User, estimate: bool) -> tuple[bool, str]:
        """Save the meal, whatever becomes of its estimate; whether it is new, and what to tell the person."""
        fields = self.cleaned_data
        with transaction.atomic():
            meal, created = Meal.objects.of(user).get_or_create(
                user=user,
                event=fields["event"] or uuid4(),
                defaults={"jpeg": fields["photo"], "note": fields["note"]},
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


class Edit(PhotoForm):
    """Everything about a meal. The page may be older than the meal (an estimate arrives while it is being edited), so
    each field carries what it showed and only what the person changed is saved."""

    eaten = forms.DateTimeField(
        label="Eaten",
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
    )
    kcal = forms.IntegerField(label="kcal", min_value=0, max_value=20000, required=False)
    protein = forms.IntegerField(label="Protein (g)", min_value=0, max_value=1000, required=False)
    remove_photo = forms.BooleanField(required=False)

    def __init__(self, data: Any = None, files: Any = None, *, meal: Meal) -> None:
        self.meal = meal
        initial = {
            "note": meal.note,
            "eaten": meal.eaten.replace(second=0, microsecond=0),
            "kcal": meal.kcal,
            "protein": meal.protein,
        }
        super().__init__(data, files, initial=initial, auto_id=f"meal-{meal.pk}-%s", label_suffix="")
        for name in initial:
            self.fields[name].show_hidden_initial = True
        self.fields["note"].widget = forms.Textarea(attrs={"rows": 1, "maxlength": 1500})
        for name in initial:
            self.fields[name].widget.attrs["class"] = "form-control"

    def clean(self) -> None:
        if self.errors:
            return
        fields, changed = self.cleaned_data, self.changed_data
        if {"kcal", "protein"} & set(changed) and (fields["kcal"] is None) != (fields["protein"] is None):
            raise forms.ValidationError("Enter both kcal and protein, or neither.")
        if "eaten" in changed and (fields["eaten"] is None or fields["eaten"] > timezone.now() + timedelta(minutes=5)):
            raise forms.ValidationError("Enter when it was eaten, not in the future.")
        if not fields["remove_photo"] and "note" not in changed:
            return  # what it has stays: an old meal may have neither, once its photo is deleted
        note = fields["note"] if "note" in changed else self.meal.note
        photo = fields["photo"] or (self.meal.jpeg and not fields["remove_photo"])
        if not note and not photo:
            raise forms.ValidationError("Keep a photo or a note.")

    def save(self) -> None:
        meal, fields, changed = self.meal, self.cleaned_data, set(self.changed_data)
        saved = []
        if "note" in changed:
            meal.note = fields["note"]
            saved += ["note"]
        if "eaten" in changed:
            meal.eaten, meal.eaten_by_hand = fields["eaten"], True
            saved += ["eaten", "eaten_by_hand"]
        if {"kcal", "protein"} & changed:
            meal.kcal, meal.protein, meal.assumptions = fields["kcal"], fields["protein"], ""
            meal.status = "saved" if meal.kcal is None else "manual"
            saved += ["kcal", "protein", "assumptions", "status"]
        if fields["photo"] or fields["remove_photo"]:
            meal.jpeg = fields["photo"]
            saved += ["jpeg"]
        if saved:
            meal.save(update_fields=saved)


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


@login_not_required
@csrf_exempt
@require_POST
def capture(request: HttpRequest) -> JsonResponse:
    header = request.headers.get("Authorization", "")
    secret = header.removeprefix("Bearer ")
    if not secret.startswith("meal_") or secret == header:
        return JsonResponse({"error": "Meal key required."}, status=401)
    key = MealKey.objects.select_related("user").filter(digest=digest(secret)).first()
    if key is None or not key.user.is_active or not can_open(key.user, "training"):
        return JsonResponse({"error": "Invalid or revoked meal key."}, status=401)
    form = Capture(request.POST, request.FILES)
    if not form.is_valid():
        return JsonResponse({"error": list(form.errors.values())[0][0]}, status=400)
    created, message = form.record(key.user, key.estimate)
    return JsonResponse({"saved": True, "created": created, "message": message}, status=201 if created else 200)


@never_cache
@require_http_methods(["GET", "POST"])
def meals(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    secret = ""
    form = Capture()
    if request.method == "POST":
        action = request.POST.get("action")
        estimate = bool(settings.OPENAI_API_KEY and request.POST.get("estimate"))
        if action == "issue":
            secret = "meal_" + secrets.token_urlsafe(32)
            MealKey.objects.update_or_create(user=user, defaults={"digest": digest(secret), "estimate": estimate})
        elif action == "revoke":
            MealKey.objects.of(user).delete()
            return redirect("training:meals")
        elif action == "add":
            form = Capture(request.POST, request.FILES)
            if form.is_valid():
                form.record(user, estimate)
                return redirect("training:meals")
        else:
            return HttpResponse(status=400)
    return render(
        request,
        "training/meals.html",
        {
            "secret": secret,
            "key": MealKey.objects.of(user).first(),
            "capture_url": request.build_absolute_uri(reverse("training:meal_capture")),
            "ai": bool(settings.OPENAI_API_KEY),
            "event": uuid4(),
            "form": form,
            **day_context(user, request.GET.get("day", "")),
        },
    )


@dataclass(frozen=True)
class Row:
    """A meal as the day lists it."""

    meal: Meal
    edit: Edit
    waiting: bool
    has_photo: bool

    @property
    def _named_by_ai(self) -> list[str]:
        """What the AI saw ("Apple ≈ 180 g") and its comment, for a meal logged without a word."""
        if self.meal.note or self.meal.status != "estimated":
            return []
        return self.meal.assumptions.split(". ", 1)

    @property
    def can_estimate(self) -> bool:
        """Whether there is anything to send (an old photo is deleted) and no estimate is on its way."""
        return not self.waiting and bool(self.meal.note or self.has_photo)

    @property
    def title(self) -> str:
        return self.meal.note or (self._named_by_ai or ["Photo" if self.has_photo else "Meal"])[0].rstrip(".")

    @property
    def detail(self) -> str:
        return " ".join(self._named_by_ai[1:]) if self._named_by_ai else self.meal.assumptions


def day_context(user: User, asked: str) -> dict[str, Any]:
    """The meals eaten on the day `asked` for (today if it is no day of the past)."""
    now, today = timezone.now(), timezone.localdate()
    try:
        day = parse_date(asked) or today
        if not 1900 <= day.year <= today.year or day > today:
            day = today
    except ValueError:
        day = today
    mine = Meal.objects.of(user).defer("jpeg")
    rows = list(mine.filter(eaten__date=day).order_by("-eaten"))
    photos = set(mine.filter(eaten__date=day).exclude(jpeg=b"").values_list("pk", flat=True))
    listed = [Row(meal, Edit(meal=meal), diary.is_waiting(meal, now), meal.pk in photos) for meal in rows]
    return {
        "rows": listed,
        "elsewhere": mine.filter(logged__date=day).exclude(eaten__date=day).order_by("-logged"),
        "day": day,
        "today": today,
        "previous": day - timedelta(days=1),
        "following": day + timedelta(days=1),
        "kcal": sum(meal.kcal or 0 for meal in rows),
        "protein": sum(meal.protein or 0 for meal in rows),
        "waiting": any(row.waiting for row in listed),
        "missing": sum(meal.kcal is None for meal in rows),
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
    """Save what was changed; with the action `estimate`, then ask the AI (again)."""
    row = get_object_or_404(Meal.objects.of(lifter(request)).select_related("user"), event=event)
    action = request.POST.get("action")
    if action == "delete":
        row.delete()
        return to_day(timezone.localdate(row.eaten))
    if action == "estimate" and not settings.OPENAI_API_KEY:
        return HttpResponse("AI estimates are unavailable.", status=503)
    form = Edit(request.POST, request.FILES, meal=row)
    if not form.is_valid():
        return HttpResponse(list(form.errors.values())[0][0], status=400, content_type="text/plain")
    if action == "estimate" and not (form.cleaned_data["note"] or row.note or form.cleaned_data["photo"] or row.jpeg):
        return HttpResponse("Add a note or a photo to estimate from.", status=400, content_type="text/plain")
    form.save()
    if action == "estimate":
        try:
            diary.request_estimate(row)
        except diary.LimitReached as limit:
            messages.warning(request, str(limit))
    return to_day(timezone.localdate(row.eaten))
