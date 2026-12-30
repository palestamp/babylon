"""The measurements tab: a check-in a day of weight, measurements and photos."""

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
        self.new = reverse("training:measurements_new")
        self.today = timezone.localdate()

    def log(self, **data: Any) -> Any:
        return self.client.post(self.new, {"day": self.today.isoformat(), **data})

    def edit(self, entry: CheckIn, **data: Any) -> Any:
        url = reverse("training:measurements_edit", args=[entry.pk])
        return self.client.post(url, {"day": entry.day.isoformat(), **data})

    def test_a_day_is_logged_and_listed(self) -> None:
        self.assertRedirects(
            self.log(weight="81,5", waist="84", photos=[picture()], views=["front"], note="after a run"), self.page
        )
        entry = CheckIn.objects.get()
        self.assertEqual((entry.user, entry.day, entry.weight), (self.me, self.today, Decimal("81.5")))
        photo = entry.photos.get()
        self.assertEqual(Image.open(BytesIO(photo.jpeg)).size, (768, 1024))
        page = self.client.get(self.page)
        for text in ("81.5 kg", "waist 84 cm", "after a run", self.new):
            self.assertContains(page, text)
        form = self.client.get(self.new)
        for text in ('placeholder="81.5"', 'placeholder="84"'):
            self.assertContains(form, text)
        shown = self.client.get(reverse("training:body_photo", args=[photo.pk]))
        self.assertEqual((shown.content, shown["Content-Type"]), (bytes(photo.jpeg), "image/jpeg"))
        self.assertIn("no-store", shown["Cache-Control"])

    def test_logging_again_adds_to_the_day(self) -> None:
        self.log(weight="81", waist="84")
        self.log(waist="83.5", photos=[picture()], views=["back"])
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
            ({"photos": [SimpleUploadedFile("x.jpg", b"no")], "views": ["front"]}, "JPEG, PNG or HEIC"),
            ({"photos": [picture(), picture()], "views": ["side", "side"]}, "each of them once"),
            ({"photos": [picture(), picture()], "views": ["side"]}, "each of them once"),
            ({"photos": [picture()], "views": ["top"]}, "each of them once"),
            ({"photos": [picture() for _ in range(4)]}, "at most 3"),
        ):
            with self.subTest(data=data):
                self.assertContains(self.log(**data), why)
        self.assertFalse(CheckIn.objects.exists())

    def test_photos_chosen_together_each_get_their_view(self) -> None:
        self.log(photos=[picture("red"), picture("lime"), picture("blue")], views=["back", "front", "side"])
        entry = CheckIn.objects.get()
        self.assertEqual(self.colours(entry), {"back": "red", "front": "lime", "side": "blue"})

    def test_without_the_script_photos_take_the_views_in_order(self) -> None:
        self.log(photos=[picture("red"), picture("lime")])
        self.assertEqual(self.colours(CheckIn.objects.get()), {"front": "red", "side": "lime"})

    @staticmethod
    def colours(entry: CheckIn) -> dict[str, str]:
        """Which picture each view shows."""
        names = {0: "red", 1: "lime", 2: "blue"}
        found = {}
        for photo in entry.photos.all():
            pixel = Image.open(BytesIO(photo.jpeg)).resize((1, 1)).tobytes()
            found[photo.view] = names[pixel.index(max(pixel))]
        return found

    def test_editing_is_the_whole_day(self) -> None:
        self.log(weight="81", waist="84", hips="100", photos=[picture("red"), picture("lime")], views=["front", "side"])
        entry = CheckIn.objects.get()
        front, side = entry.photos.get(view="front"), entry.photos.get(view="side")
        shown = self.client.get(reverse("training:measurements_edit", args=[entry.pk]))
        self.assertContains(shown, 'value="84"')
        yesterday = (self.today - timedelta(days=1)).isoformat()
        self.assertRedirects(self.edit(entry, day=yesterday, waist="83", **{f"kept_{side.pk}": ""}), self.page)
        entry.refresh_from_db()
        self.assertEqual((entry.day.isoformat(), entry.weight), (yesterday, None))
        self.assertEqual(list(entry.measures.values_list("part", "cm")), [("waist", Decimal(83))])
        self.assertEqual(self.colours(entry), {"front": "red"})
        self.assertContains(self.edit(entry, **{f"kept_{front.pk}": ""}), "Enter a weight")

    def test_photos_trade_views_and_make_room_for_a_new_one(self) -> None:
        self.log(photos=[picture("red"), picture("lime")], views=["front", "side"])
        entry = CheckIn.objects.get()
        front, side = entry.photos.get(view="front"), entry.photos.get(view="side")
        self.edit(entry, **{f"kept_{front.pk}": "side", f"kept_{side.pk}": "front"})
        self.assertEqual(self.colours(entry), {"front": "lime", "side": "red"})
        front = entry.photos.get(view="front")
        self.assertContains(self.edit(entry, photos=[picture("blue")], views=["front"]), "each of them once")
        self.edit(entry, photos=[picture("blue")], views=["front"], **{f"kept_{front.pk}": "back"})
        self.assertEqual(self.colours(entry), {"front": "blue", "side": "red", "back": "lime"})

    def test_a_day_cannot_move_onto_another(self) -> None:
        self.log(weight="81")
        other = CheckIn.objects.create(user=self.me, day=self.today - timedelta(days=1), weight=80)
        CheckIn.objects.create(user=lifter("her"), day=self.today - timedelta(days=2), weight=60)
        self.assertContains(self.edit(other, day=self.today.isoformat(), weight="80"), "has a check-in already")
        self.assertRedirects(self.edit(other, day=(self.today - timedelta(days=2)).isoformat(), weight="80"), self.page)

    def test_deleting_a_day_takes_everything_of_it(self) -> None:
        self.log(weight="81", waist="84", photos=[picture()])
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
