"""Safari uses login + CSRF. Shortcuts accepts only a dedicated write-only secret."""

import hashlib
import secrets
from datetime import timedelta
from io import BytesIO
from uuid import UUID, uuid4

from django import forms
from django.conf import settings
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

from webapp.access import can_open

from ..models import Meal, MealKey
from ..tasks import estimate_meal
from .common import lifter


class Capture(forms.Form):
    event = forms.UUIDField(required=False)
    note = forms.CharField(max_length=1500, required=False)
    photo = forms.FileField(required=False)

    def clean_photo(self) -> bytes:
        upload: UploadedFile[bytes] | None = self.cleaned_data["photo"]
        if not upload:
            return b""
        if upload.size is None or upload.size > 8 * 1024 * 1024:
            raise forms.ValidationError("Limit photos to 8 MB.")
        try:
            with Image.open(upload, formats=["JPEG", "PNG"]) as source:
                if source.width * source.height > 20000000:
                    raise forms.ValidationError("Resize the photo to 20 MP or less.")
                source.thumbnail((1024, 1024))
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.info.clear()
                out = BytesIO()
                image.save(out, format="JPEG", quality=82)
                return out.getvalue()
        except (Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
            raise forms.ValidationError("Use a JPEG or PNG photo.") from exc

    def clean(self) -> None:
        if not self.errors and not self.cleaned_data.get("photo") and not self.cleaned_data.get("note"):
            raise forms.ValidationError("Add a photo or note.")

    def record(self, user: User, estimate: bool) -> bool:
        fields = self.cleaned_data
        pending = estimate and bool(settings.OPENAI_API_KEY)
        with transaction.atomic():
            meal, created = Meal.objects.of(user).get_or_create(
                user=user,
                event=fields["event"] or uuid4(),
                defaults={"jpeg": fields["photo"], "note": fields["note"], "status": "pending" if pending else "saved"},
            )
            if created and pending:
                estimate_meal.enqueue(meal.pk)
        return created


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
    created = form.record(key.user, key.estimate)
    return JsonResponse({"saved": True, "created": created}, status=201 if created else 200)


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
    today = timezone.localdate()
    try:
        day = parse_date(request.GET.get("day", "")) or today
        if not 1900 <= day.year <= today.year or day > today:
            day = today
    except ValueError:
        day = today
    rows = list(Meal.objects.of(user).filter(logged__date=day).defer("jpeg").order_by("-logged"))
    return render(
        request,
        "training/meals.html",
        {
            "secret": secret,
            "key": MealKey.objects.of(user).first(),
            "ai": bool(settings.OPENAI_API_KEY),
            "event": uuid4(),
            "form": form,
            "rows": rows,
            "day": day,
            "today": today,
            "previous": day - timedelta(days=1),
            "following": day + timedelta(days=1),
            "kcal": sum(m.kcal or 0 for m in rows),
            "protein": sum(m.protein or 0 for m in rows),
            "pending": any(m.status == "pending" for m in rows),
            "missing": sum(m.kcal is None for m in rows),
            "photos": set(
                Meal.objects.of(user).filter(logged__date=day).exclude(jpeg=b"").values_list("pk", flat=True)
            ),
        },
    )


@never_cache
@require_GET
def photo(request: HttpRequest, event: UUID) -> HttpResponse:
    row = get_object_or_404(Meal.objects.of(lifter(request)).exclude(jpeg=b""), event=event)
    return HttpResponse(bytes(row.jpeg), content_type="image/jpeg")


@require_POST
def correct(request: HttpRequest, event: UUID) -> HttpResponse:
    row = get_object_or_404(Meal.objects.of(lifter(request)), event=event)
    day = timezone.localdate(row.logged)
    if request.POST.get("action") == "estimate":
        if not settings.OPENAI_API_KEY:
            return HttpResponse("AI estimates are unavailable.", status=503)
        note = request.POST.get("note", row.note).strip()
        if len(note) > 1500 or (not note and not row.jpeg):
            return HttpResponse("Add a photo or a note of up to 1500 characters.", status=400)
        with transaction.atomic():
            eligible = Meal.objects.of(lifter(request)).filter(pk=row.pk, status__in=["saved", "review"])
            if eligible.update(status="pending", assumptions="", note=note):
                estimate_meal.enqueue(row.pk)
    elif request.POST.get("action") == "delete":
        row.delete()
    else:
        try:
            kcal = int(request.POST.get("kcal", ""))
            protein = int(request.POST.get("protein", ""))
        except ValueError:
            return HttpResponse("Enter whole numbers.", status=400)
        if not (0 <= kcal <= 20000 and 0 <= protein <= 1000):
            return HttpResponse(status=400)
        row.kcal, row.protein, row.status, row.assumptions = kcal, protein, "manual", ""
        row.save(update_fields=["kcal", "protein", "status", "assumptions"])
    return redirect(reverse("training:meals", query={"day": day.isoformat()}))
