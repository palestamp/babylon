"""The measurements tab: weight, measurements and photos of oneself, one check-in a day."""

from datetime import date
from typing import Any

from django import forms
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.html import format_html
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..models import CheckIn, CheckInMeasure, CheckInPhoto
from ..photos import PhotosField
from .common import lifter

PAGE = 50  # check-ins listed at a time
PARTS = CheckInMeasure.Part
VIEWS = CheckInPhoto.View


def number(label: str, *, most: int) -> forms.DecimalField:
    """A number a phone keyboard types, optional."""
    field = forms.DecimalField(label=label, min_value=1, max_value=most, decimal_places=2, required=False)
    field.widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})
    return field


class PhotoTaken(Exception):
    """The day has another photo of this view: only changing the check-in replaces one."""

    def __init__(self, entry: CheckIn, views: list[str]) -> None:
        super().__init__(views)
        self.entry, self.views = entry, views

    def said(self) -> str:
        photos = " and ".join(self.views)
        return format_html(
            'This day already has a {} photo, so nothing was saved. <a href="{}">Change that day</a> to replace it.',
            photos,
            reverse("training:measurements_edit", args=[self.entry.pk]),
        )


class CheckInForm(forms.Form):
    """One day. A new check-in adds what is given to its day; with `check_in`, the form is all there is to that day, so
    an emptied field is removed."""

    day = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    weight = number("kg", most=500)
    note = forms.CharField(max_length=500, required=False)
    photos = PhotosField(label="photos", most=len(VIEWS))

    def __init__(
        self, data: QueryDict | None = None, files: Any = None, *, user: User, check_in: CheckIn | None = None
    ):
        self.user, self.check_in = user, check_in
        initial: dict[str, Any] = {"day": timezone.localdate()}
        if check_in:
            initial = {"day": check_in.day, "weight": check_in.weight, "note": check_in.note}
            initial |= {measure.part: measure.cm for measure in check_in.measures.all()}
            initial = {name: f"{v.normalize():f}" if hasattr(v, "normalize") else v for name, v in initial.items()}
        self.kept = list(check_in.photos.all()) if check_in else []
        if data is not None:
            data = data.copy()
            for name in ("weight", *PARTS.values):
                data[name] = data.get(name, "").replace(",", ".")
        self.views = data.getlist("views") if data is not None else []
        super().__init__(data, files, initial=initial, label_suffix="")
        for part in PARTS:
            self.fields[part.value] = number(part.label, most=300)
        for name in ("day", "weight", "note", *PARTS.values):
            self.fields[name].widget.attrs["class"] = "form-control"
        if not check_in:
            self.fields["day"].widget.attrs |= {
                "hx-get": reverse("training:measurements_day"),
                "hx-target": "#on-day",
                "hx-swap": "outerHTML",
                "hx-trigger": "change",
            }

    @property
    def measures(self) -> list[forms.BoundField]:
        return [self[part] for part in PARTS.values]

    @property
    def measures_open(self) -> bool:
        """Whether to show the measurements unasked: there are some, or something is wrong with one."""
        return any(field.value() or field.errors for field in self.measures)

    def kept_view(self, photo: CheckInPhoto) -> str:
        """What a photo the day has already is to show from now on; nothing removes it."""
        view: str = self.data.get(f"kept_{photo.pk}", photo.view)
        return view

    @property
    def photo_seed(self) -> list[dict[str, Any]]:
        """The day's photos, for the page's `photoPicker`."""
        return [
            {"pk": photo.pk, "src": reverse("training:body_photo", args=[photo.pk]), "view": self.kept_view(photo)}
            for photo in self.kept
        ]

    def hint(self, latest: dict[str, Any]) -> None:
        """Show the last value of each number in its empty field."""
        for name, value in latest.items():
            self.fields[name].widget.attrs["placeholder"] = f"{value.normalize():f}"

    def clean_day(self) -> date:
        day: date = self.cleaned_data["day"]
        if day > timezone.localdate():
            raise forms.ValidationError("Choose today or a day before it.")
        others = CheckIn.objects.of(self.user).filter(day=day)
        if self.check_in and others.exclude(pk=self.check_in.pk).exists():
            raise forms.ValidationError("That day has a check-in already: change that one.")
        return day

    def clean(self) -> None:
        if self.errors:
            return
        fields = self.cleaned_data
        kept = [view for photo in self.kept if (view := self.kept_view(photo))]
        # the page sends a view for each new photo; without its script they take the free ones in order
        if not self.check_in:
            kept_that_day = CheckInPhoto.objects.of(self.user).filter(check_in__day=fields["day"])
            used = set(kept_that_day.values_list("view", flat=True)) if not self.views and fields["photos"] else set()
        else:
            used = set(kept)
        free = [view for view in VIEWS.values if view not in used]
        chosen = self.views or free[: len(fields["photos"])]
        views = kept + chosen
        if len(chosen) != len(fields["photos"]) or len(set(views)) != len(views) or not set(views) <= set(VIEWS.values):
            raise forms.ValidationError("Choose front, side or back for each photo, each of them once.")
        self.new_photos = dict(zip(chosen, fields["photos"], strict=True))
        if not views and not any(fields[name] for name in ("weight", "note", *PARTS.values)):
            raise forms.ValidationError("Enter a weight, a measurement, a photo or a note.")

    def save(self) -> None:
        """Raises `PhotoTaken`, having written nothing, rather than replace a photo the form didn't show."""
        fields = self.cleaned_data
        changed = [photo for photo in self.kept if self.kept_view(photo) != photo.view]
        with (
            transaction.atomic()
        ):  # SQLite's transactions are IMMEDIATE: no photo arrives between the check and the save
            entry = self.check_in or CheckIn.objects.of(self.user).filter(day=fields["day"]).first()
            jpegs = {view: photo.jpeg for photo in changed if (view := self.kept_view(photo))} | self.new_photos
            if entry:
                freed = {photo.pk for photo in changed}
                taken = [
                    photo.view
                    for photo in CheckInPhoto.objects.filter(check_in=entry, view__in=jpegs).exclude(pk__in=freed)
                    if bytes(photo.jpeg) != bytes(jpegs[photo.view])  # the same one sent twice is saved already
                ]
                if taken:
                    raise PhotoTaken(entry, sorted(taken, key=VIEWS.values.index))
            entry = entry or CheckIn.objects.create(user=self.user, day=fields["day"])
            entry.day = fields["day"]
            if self.check_in or fields["weight"]:
                entry.weight = fields["weight"]
            if self.check_in or fields["note"]:
                entry.note = fields["note"]
            entry.save()
            for part in PARTS.values:
                if fields[part]:
                    entry.measures.update_or_create(part=part, defaults={"cm": fields[part]})
                elif self.check_in:
                    entry.measures.filter(part=part).delete()
            entry.photos.filter(pk__in=[photo.pk for photo in changed]).delete()  # first: two may trade views
            for view, jpeg in jpegs.items():
                entry.photos.update_or_create(view=view, defaults={"jpeg": jpeg})


def whole(user: User) -> Any:
    """A person's check-ins with all there is to them except the pictures themselves."""
    photos = Prefetch("photos", queryset=CheckInPhoto.objects.defer("jpeg"))
    return CheckIn.objects.of(user).prefetch_related("measures", photos)


def saved(form: CheckInForm) -> bool:
    """Whether a submitted form could be saved; what is wrong is said on it."""
    if not form.is_valid():
        return False
    try:
        form.save()
    except PhotoTaken as error:
        form.add_error(None, error.said())
        return False
    return True


def on_day(user: User, day: str) -> dict[str, Any]:
    """What a day has already, for the page of a new check-in (`day` as the form posts it)."""
    try:
        wanted = parse_date(day)
    except ValueError:
        wanted = None
    entry = whole(user).filter(day=wanted).first() if wanted else None
    taken = [photo.view for photo in entry.photos.all()] if entry else []
    return {"on_day": entry, "taken": " ".join(sorted(taken, key=VIEWS.values.index))}


def latest_values(user: User) -> dict[str, Any]:
    """The last weight and the last of each measurement, looked for in the latest check-ins."""
    latest: dict[str, Any] = {}
    for entry in CheckIn.objects.of(user).prefetch_related("measures")[:PAGE]:
        if entry.weight is not None:
            latest.setdefault("weight", entry.weight)
        for measure in entry.measures.all():
            latest.setdefault(measure.part, measure.cm)
    return latest


@never_cache
@require_GET
def measurements(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    try:
        until = parse_date(request.GET.get("until", ""))
    except ValueError:
        until = None
    entries = whole(user)
    if until:
        entries = entries.filter(day__lte=until)
    listed = list(entries[: PAGE + 1])
    rows, older = listed[:PAGE], listed[PAGE:]
    context = {"rows": rows, "older": older[0].day if older else None, "until": until}
    return render(request, "training/measurements.html", context)


@never_cache
@require_http_methods(["GET", "POST"])
def measurements_new(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    form = CheckInForm(request.POST, request.FILES, user=user) if request.method == "POST" else CheckInForm(user=user)
    if form.is_bound and saved(form):
        return redirect("training:measurements")
    form.hint(latest_values(user))
    day = form["day"].value()  # a date until it is posted, then the text of one
    context = {"form": form} | on_day(user, str(day or ""))
    return render(request, "training/measurements_edit.html", context)


@never_cache
@require_GET
def measurements_day(request: HttpRequest) -> HttpResponse:
    context = on_day(lifter(request), request.GET.get("day", ""))
    return render(request, "training/partials/on_day.html", context)


@never_cache
@require_http_methods(["GET", "POST"])
def measurements_edit(request: HttpRequest, pk: int) -> HttpResponse:
    user = lifter(request)
    entry = get_object_or_404(whole(user), pk=pk)
    if request.method == "POST":
        form = CheckInForm(request.POST, request.FILES, user=user, check_in=entry)
        if saved(form):
            return redirect("training:measurements")
    else:
        form = CheckInForm(user=user, check_in=entry)
    return render(request, "training/measurements_edit.html", {"form": form, "entry": entry})


@require_POST
def measurements_delete(request: HttpRequest, pk: int) -> HttpResponse:
    get_object_or_404(CheckIn.objects.of(lifter(request)), pk=pk).delete()
    return redirect("training:measurements")


@never_cache
@require_GET
def body_photo(request: HttpRequest, pk: int) -> HttpResponse:
    row = get_object_or_404(CheckInPhoto.objects.of(lifter(request)), pk=pk)
    return HttpResponse(bytes(row.jpeg), content_type="image/jpeg")
