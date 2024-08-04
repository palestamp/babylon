from __future__ import annotations
import typing as t
import logging
from datetime import timedelta, datetime, timezone
import io

from PIL import Image
import requests
from django.db import models
from django.urls import reverse

from .images import get_most_frequent_border_color, rgb_to_hex


logger = logging.getLogger(__name__)


MAX_PRICE_UPDATE_INTERVAL = timedelta(days=60)
THUMBNAIL_BOX = (200, 200)


class Book(models.Model):
    isbn = models.CharField(max_length=20, null=True, blank=True)
    title = models.CharField(max_length=500, null=True, blank=True)
    description = models.TextField(null=True)
    author = models.CharField(max_length=200, null=True, blank=True)
    publisher = models.CharField(max_length=200, null=True, blank=True)
    publish_year = models.PositiveIntegerField(null=True, blank=True)
    first_publish_year = models.PositiveIntegerField(null=True, blank=True)
    language_code = models.CharField(max_length=2, null=True, blank=True)
    number_of_pages = models.PositiveIntegerField(null=True, blank=True)
    goodreads_id = models.CharField(max_length=32, null=True, blank=True)
    image_link = models.CharField(max_length=1000, null=True, blank=True)
    image_border_color = models.CharField(max_length=6, null=True, blank=True)

    purchase_date = models.DateField(null=True)
    purchase_price = models.PositiveIntegerField(null=True)

    read_date = models.DateField(null=True)

    def save(self, *args, **kwargs):
        self._extract_border_color()
        super().save(*args, **kwargs)

        # we need to have a pk on Book model by now
        self._save_thumbnail()

    def _save_thumbnail(self):
        try:
            response = requests.get(self.image_link_failover, stream=True)
            img_data = ImageData(book=self, original_image_blob=response.content)
            img_data.save()
            return img_data
        except Exception as e:
            logger.exception("failed to save thumbnail", stack_info=True, stacklevel=2)

    def _extract_border_color(self):
        # TODO: this re-processes image every time

        try:
            response = requests.get(self.image_link_failover, stream=True)
            image = Image.open(response.raw)
            r, g, b = get_most_frequent_border_color(image)
            self.image_border_color = rgb_to_hex(r, g, b)
        except Exception as e:
            logger.exception("failed to get band color", stack_info=True, stacklevel=2)

    def __str__(self):
        return f"{self.title} by {self.author}"

    @classmethod
    def from_kwargs(cls, **kwargs) -> t.Self:
        valid_fields = {f.name for f in cls._meta.fields}
        out = {k: v for k, v in kwargs.items() if k in valid_fields}
        return cls(**out)

    def has_related_book_image(self):
        return hasattr(self, "book_image")

    @property
    def thumbnail_url(self):
        if self.has_related_book_image():
            return reverse("book_thumbnail", args=(self.book_image.book_id,))
        return self.image_link_failover

    @property
    def cover_url(self):
        if self.has_related_book_image():
            return reverse("book_cover", args=(self.book_image.book_id,))
        return self.image_link_failover

    @property
    def image_link_failover(self) -> str:
        if self.image_link:
            return self.image_link
        return f"https://pictures.abebooks.com/isbn/{ self.isbn }-nl-300.jpg"

    def incomplete_fields(self) -> list[str]:
        necessary_fields = [
            "title",
            "description",
            "author",
            "publisher",
            "publish_year",
            "first_publish_year",
            "language_code",
            "number_of_pages",
            "goodreads_id",
        ]

        complete_fields = set(
            k.name for k in self._meta.fields if getattr(self, k.name)
        )
        incomplete_fields = list(set(necessary_fields).difference(complete_fields))
        return incomplete_fields

    def latest_price_update(self) -> PriceUpdate | None:
        return self.priceupdate_set.order_by("-timestamp").first()

    def needs_price_update(self) -> bool:
        latest_known_update = self.latest_price_update()
        if not latest_known_update:
            return True

        latest_possible = latest_known_update.timestamp + MAX_PRICE_UPDATE_INTERVAL
        return latest_possible <= datetime.now(timezone.utc)

    def has_purchase_info(self) -> bool:
        return bool(self.purchase_date and self.purchase_price)


class PriceUpdate(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE)
    timestamp = models.DateTimeField()


class Price(models.Model):
    price_update = models.ForeignKey(PriceUpdate, on_delete=models.CASCADE)
    distributor = models.CharField(max_length=200)
    book_price = models.PositiveIntegerField()
    shipping_cost = models.PositiveIntegerField()


class ImageData(models.Model):
    book = models.OneToOneField(
        Book,
        primary_key=True,
        related_name="book_image",
        on_delete=models.CASCADE,
    )

    original_image_blob = models.BinaryField()
    thumbnail_image_blob = models.BinaryField(null=True, blank=True)

    def save(self, *args, **kwargs):
        self.generate_thumbnail()
        super().save(*args, **kwargs)

    def generate_thumbnail(self):
        img = Image.open(io.BytesIO(self.original_image_blob))
        img.thumbnail(THUMBNAIL_BOX)
        img = img.convert("RGB")

        thumb_io = io.BytesIO()
        img.save(thumb_io, format="JPEG")
        self.thumbnail_image_blob = thumb_io.getvalue()
