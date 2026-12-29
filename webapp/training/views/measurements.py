"""The body tab: weight, measurements and photos of oneself, one check-in a day."""

from datetime import date
from typing import Any

from django import forms
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..models import CheckIn, CheckInMeasure, CheckInPhoto
from ..photos import PhotoField
from .common import lifter

PAGE = 50  # check-ins listed at a time
PARTS = CheckInMeasure.Part
VIEWS = CheckInPhoto.View


def number(label: str, *, most: int) -> forms.DecimalField:
    """A number a phone keyboard types, optional."""
    field = forms.DecimalField(label=label, min_value=1, max_value=most, decimal_places=2, required=False)
    field.widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})
    return field


class CheckInForm(forms.Form):
    """One day. A new check-in adds what is given to its day; with `check_in`, the form is all there is to that day, so
    an emptied field is removed."""

    day = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    weight = number("kg", most=500)
    note = forms.CharField(max_length=500, required=False)

    def __init__(
        self, data: QueryDict | None = None, files: Any = None, *, user: User, check_in: CheckIn | None = None
    ):
        self.user, self.check_in = user, check_in
        initial: dict[str, Any] = {"day": timezone.localdate()}
        if check_in:
            initial = {"day": check_in.day, "weight": check_in.weight, "note": check_in.note}
            initial |= {measure.part: measure.cm for measure in check_in.measures.all()}
            initial = {name: f"{v.normalize():f}" if hasattr(v, "normalize") else v for name, v in initial.items()}
        self.kept = {photo.view: photo for photo in check_in.photos.all()} if check_in else {}
        if data is not None:
            data = data.copy()
            for name in ("weight", *PARTS.values):
                data[name] = data.get(name, "").replace(",", ".")
        super().__init__(data, files, initial=initial, label_suffix="")
        for part in PARTS:
            self.fields[part.value] = number(part.label, most=300)
        for view in VIEWS:
            self.fields[view.value] = PhotoField(label=view.label)
            self.fields[f"remove_{view.value}"] = forms.BooleanField(required=False)
        for name in ("day", "weight", "note", *PARTS.values):
            self.fields[name].widget.attrs["class"] = "form-control"

    @property
    def measures(self) -> list[forms.BoundField]:
        return [self[part] for part in PARTS.values]

    @property
    def measures_open(self) -> bool:
        """Whether to show the measurements unasked: there are some, or something is wrong with one."""
        return any(field.value() or field.errors for field in self.measures)

    @property
    def photos(self) -> list[tuple[forms.BoundField, CheckInPhoto | None]]:
        return [(self[view], self.kept.get(view)) for view in VIEWS.values]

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
        kept = any(not fields[f"remove_{view}"] for view in self.kept)
        if not kept and not any(fields[name] for name in ("weight", "note", *PARTS.values, *VIEWS.values)):
            raise forms.ValidationError("Enter a weight, a measurement, a photo or a note.")

    def save(self) -> None:
        fields = self.cleaned_data
        with transaction.atomic():
            entry = self.check_in or CheckIn.objects.get_or_create(user=self.user, day=fields["day"])[0]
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
            for view in VIEWS.values:
                if fields[view]:
                    entry.photos.update_or_create(view=view, defaults={"jpeg": fields[view]})
                elif fields[f"remove_{view}"]:
                    entry.photos.filter(view=view).delete()


def whole(user: User) -> Any:
    """A person's check-ins with all there is to them except the pictures themselves."""
    photos = Prefetch("photos", queryset=CheckInPhoto.objects.defer("jpeg"))
    return CheckIn.objects.of(user).prefetch_related("measures", photos)


@never_cache
@require_http_methods(["GET", "POST"])
def measurements(request: HttpRequest) -> HttpResponse:
    user = lifter(request)
    form = CheckInForm(request.POST, request.FILES, user=user) if request.method == "POST" else CheckInForm(user=user)
    if form.is_bound and form.is_valid():
        form.save()
        return redirect("training:measurements")
    try:
        until = parse_date(request.GET.get("until", ""))
    except ValueError:
        until = None
    entries = whole(user)
    if until:
        entries = entries.filter(day__lte=until)
    listed = list(entries[: PAGE + 1])
    rows, older = listed[:PAGE], listed[PAGE:]
    latest: dict[str, Any] = {}
    for entry in rows:
        if entry.weight is not None:
            latest.setdefault("weight", entry.weight)
        for measure in entry.measures.all():
            latest.setdefault(measure.part, measure.cm)
    form.hint(latest)
    context = {"form": form, "rows": rows, "older": older[0].day if older else None, "until": until}
    return render(request, "training/measurements.html", context)


@never_cache
@require_http_methods(["GET", "POST"])
def measurements_edit(request: HttpRequest, pk: int) -> HttpResponse:
    user = lifter(request)
    entry = get_object_or_404(whole(user), pk=pk)
    if request.method == "POST":
        form = CheckInForm(request.POST, request.FILES, user=user, check_in=entry)
        if form.is_valid():
            form.save()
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
