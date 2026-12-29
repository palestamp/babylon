"""The body tab: a check-in a day of weight, measurements and photos."""

from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from training.models import CheckIn, CheckInMeasure, CheckInPhoto
from training.tasks import PHOTOS_KEPT, purge_meal_photos
from training.views import measurements

from .factories import lifter


def picture(colour: str = "red") -> SimpleUploadedFile:
    buf = BytesIO()
    Image.new("RGB", (1500, 2000), colour).save(buf, format="JPEG")
    return SimpleUploadedFile("me.jpg", buf.getvalue())


class MeasurementsTests(TestCase):
    def setUp(self) -> None:
        self.me = lifter()
        self.client.force_login(self.me)
        self.page = reverse("training:measurements")
        self.today = timezone.localdate()

    def log(self, **data: Any) -> Any:
        return self.client.post(self.page, {"day": self.today.isoformat(), **data})

    def edit(self, entry: CheckIn, **data: Any) -> Any:
        url = reverse("training:measurements_edit", args=[entry.pk])
        return self.client.post(url, {"day": entry.day.isoformat(), **data})

    def test_a_day_is_logged_and_listed(self) -> None:
        self.assertRedirects(self.log(weight="81,5", waist="84", front=picture(), note="after a run"), self.page)
        entry = CheckIn.objects.get()
        self.assertEqual((entry.user, entry.day, entry.weight), (self.me, self.today, Decimal("81.5")))
        photo = entry.photos.get()
        self.assertEqual(Image.open(BytesIO(photo.jpeg)).size, (768, 1024))
        page = self.client.get(self.page)
        for text in ("81.5 kg", "waist 84 cm", "after a run", 'placeholder="81.5"', 'placeholder="84"'):
            self.assertContains(page, text)
        shown = self.client.get(reverse("training:body_photo", args=[photo.pk]))
        self.assertEqual((shown.content, shown["Content-Type"]), (bytes(photo.jpeg), "image/jpeg"))
        self.assertIn("no-store", shown["Cache-Control"])

    def test_logging_again_adds_to_the_day(self) -> None:
        self.log(weight="81", waist="84")
        self.log(waist="83.5", back=picture())
        entry = CheckIn.objects.get()
        self.assertEqual((entry.weight, entry.measures.get().cm), (Decimal(81), Decimal("83.5")))
        self.assertEqual(entry.photos.get().view, "back")

    def test_what_is_refused(self) -> None:
        tomorrow = (self.today + timedelta(days=1)).isoformat()
        for data, why in (
            ({}, "Enter a weight"),
            ({"weight": "heavy"}, "Enter a number"),
            ({"weight": "0"}, "greater than or equal to 1"),
            ({"weight": "80", "day": tomorrow}, "today or a day before"),
            ({"front": SimpleUploadedFile("x.jpg", b"no")}, "JPEG, PNG or HEIC"),
        ):
            with self.subTest(data=data):
                self.assertContains(self.log(**data), why)
        self.assertFalse(CheckIn.objects.exists())

    def test_editing_is_the_whole_day(self) -> None:
        self.log(weight="81", waist="84", hips="100", front=picture(), side=picture())
        entry = CheckIn.objects.get()
        shown = self.client.get(reverse("training:measurements_edit", args=[entry.pk]))
        self.assertContains(shown, 'value="84"')
        yesterday = (self.today - timedelta(days=1)).isoformat()
        self.assertRedirects(self.edit(entry, day=yesterday, waist="83", remove_side="on"), self.page)
        entry.refresh_from_db()
        self.assertEqual((entry.day.isoformat(), entry.weight), (yesterday, None))
        self.assertEqual(list(entry.measures.values_list("part", "cm")), [("waist", Decimal(83))])
        self.assertEqual(entry.photos.get().view, "front")
        self.assertContains(self.edit(entry, remove_front="on"), "Enter a weight")

    def test_a_day_cannot_move_onto_another(self) -> None:
        self.log(weight="81")
        other = CheckIn.objects.create(user=self.me, day=self.today - timedelta(days=1), weight=80)
        CheckIn.objects.create(user=lifter("her"), day=self.today - timedelta(days=2), weight=60)
        self.assertContains(self.edit(other, day=self.today.isoformat(), weight="80"), "has a check-in already")
        self.assertRedirects(self.edit(other, day=(self.today - timedelta(days=2)).isoformat(), weight="80"), self.page)

    def test_deleting_a_day_takes_everything_of_it(self) -> None:
        self.log(weight="81", waist="84", front=picture())
        self.client.post(reverse("training:measurements_delete", args=[CheckIn.objects.get().pk]))
        for model in (CheckIn, CheckInMeasure, CheckInPhoto):
            self.assertFalse(model._default_manager.exists())

    def test_older_days_are_a_page_away(self) -> None:
        CheckIn.objects.bulk_create(
            CheckIn(user=self.me, day=self.today - timedelta(days=n), weight=80) for n in range(measurements.PAGE + 1)
        )
        first = self.client.get(self.page)
        self.assertEqual(len(first.context["rows"]), measurements.PAGE)
        rest = self.client.get(self.page, {"until": first.context["older"].isoformat()})
        self.assertEqual([row.day for row in rest.context["rows"]], [self.today - timedelta(days=measurements.PAGE)])
        self.assertEqual(self.client.get(self.page, {"until": "2026-02-31"}).status_code, 200)

    def test_photos_of_the_body_are_not_purged_with_the_meals(self) -> None:
        entry = CheckIn.objects.create(user=self.me, day=self.today - PHOTOS_KEPT - timedelta(days=30))
        CheckInPhoto.objects.create(check_in=entry, view="front", jpeg=b"me")
        purge_meal_photos.call()
        self.assertEqual(bytes(CheckInPhoto.objects.get().jpeg), b"me")
