from __future__ import annotations
import typing as t
import logging
from datetime import timedelta, datetime, timezone
from PIL import Image

import requests
from django.db import models

from .images import get_most_frequent_border_color, rgb_to_hex

logger = logging.getLogger(__name__)

MAX_PRICE_UPDATE_INTERVAL = timedelta(days=60)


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

    def save(self, *args, **kwargs):
        self._extract_border_color()
        super().save(*args, **kwargs)

    def _extract_border_color(self):
        # TODO: this will lead to stale border color if link has changed
        # but there is no out-of-the-box way to check if field has changed
        if self.image_border_color:
            return

        try:
            resp = requests.get(self.image, stream=True)
            image = Image.open(resp.raw)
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

    @property
    def image(self) -> str:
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

        complete_fields = set(k for k, v in self.__dict__.items() if v)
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
        return self.purchase_date and self.purchase_price


class PriceUpdate(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE)
    timestamp = models.DateTimeField()


class Price(models.Model):
    price_update = models.ForeignKey(PriceUpdate, on_delete=models.CASCADE)
    distributor = models.CharField(max_length=200)
    book_price = models.PositiveIntegerField()
    shipping_cost = models.PositiveIntegerField()
