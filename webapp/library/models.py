from __future__ import annotations

import io
import logging
import re
import typing as t

import requests
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.urls import reverse
from PIL import Image

from .images import get_most_frequent_border_color, rgb_to_hex

logger = logging.getLogger(__name__)


THUMBNAIL_BOX = (200, 200)
TAG_RE = r"(#[a-zA-Z0-9][a-zA-Z0-9-/]*)"


class RecentBookManager(models.Manager):
    def get_queryset(self):
        start = "2022-01-01"
        return (
            super()
            .get_queryset()
            .filter(purchase_date__gte=start)
            .filter(Q(reviews__date_read__gte=start) | Q(reviews__isnull=True))
            .distinct()
        )


class Book(models.Model):
    isbn = models.CharField(max_length=20, blank=True)
    title = models.CharField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    author = models.CharField(max_length=200, blank=True)
    publisher = models.CharField(max_length=200, blank=True)
    publish_year = models.IntegerField(null=True, blank=True)
    first_publish_year = models.IntegerField(null=True, blank=True)
    language_code = models.CharField(max_length=2, blank=True)
    number_of_pages = models.PositiveIntegerField(null=True, blank=True)
    goodreads_id = models.CharField(max_length=32, blank=True)
    image_link = models.CharField(max_length=1000, blank=True)
    image_border_color = models.CharField(max_length=6, blank=True)

    purchase_date = models.DateField(null=True)
    purchase_price = models.PositiveIntegerField(null=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = models.Manager()
    recent = RecentBookManager()

    def __str__(self):
        return f"{self.title} by {self.author}"

    def save(self, *args, image_link_changed=True, generate_embedding=True, **kwargs):
        with transaction.atomic():
            if image_link_changed:
                self._extract_border_color()

            super().save(*args, **kwargs)

            if image_link_changed:
                self._save_thumbnail()

        if generate_embedding:
            self._generate_embedding_async()

    def _save_thumbnail(self):
        if not self.image_link_failover:
            logger.warning(
                f"No image link provided for book {self.pk}, skipping thumbnail generation."
            )
            return
        try:
            logger.info(f"Saving thumbnail for {self.image_link_failover}")
            response = requests.get(self.image_link_failover, stream=True, timeout=10)
            response.raise_for_status()  # Raise HTTPError for bad responses
            ImageData.objects.update_or_create(
                book=self, defaults={"original_image_blob": response.content}
            )
        except requests.RequestException as e:
            logger.error(f"Failed to fetch image for thumbnail for book {self.pk}: {e}")
        except Exception as e:
            logger.exception(
                f"Failed to save thumbnail for book {self.pk}: {e}",
                stack_info=True,
                stacklevel=2,
            )

    def _extract_border_color(self):
        logger.info(f"Extracting border color for {self.image_link_failover}")
        try:
            response = requests.get(self.image_link_failover, stream=True)
            image = Image.open(response.raw)
            r, g, b = get_most_frequent_border_color(image)
            self.image_border_color = rgb_to_hex(r, g, b)
        except requests.RequestException as e:
            logger.error(
                f"Failed to fetch image for border color extraction for book {self.pk}: {e}"
            )
        except Exception as e:
            logger.exception(
                f"Failed to extract border color for book {self.pk}: {e}",
                stack_info=True,
                stacklevel=2,
            )

    def _generate_embedding_async(self):
        """Generate embedding for this book asynchronously."""
        # Import here to avoid circular imports
        from .services.book_embedder import BookEmbedder

        # Only generate if book has sufficient content
        if not (self.title and self.author):
            logger.debug(
                f"Skipping embedding generation for book {self.id}: insufficient content"
            )
            return

        try:
            embedder = BookEmbedder()
            embedder.generate_embedding(self)
        except Exception as e:
            logger.error(f"Failed to generate embedding for book {self.id}: {e}")

    @classmethod
    def from_kwargs(cls, **kwargs) -> t.Self:
        valid_fields = {f.name for f in cls._meta.fields}
        out = {k: v for k, v in kwargs.items() if k in valid_fields}
        return cls(**out)

    @property
    def thumbnail_url(self):
        if hasattr(self, "book_image"):
            return reverse("library:book_thumbnail", args=(self.book_image.book_id,))
        return self.image_link_failover

    @property
    def cover_url(self):
        if hasattr(self, "book_image"):
            return reverse("library:book_cover", args=(self.book_image.book_id,))
        return self.image_link_failover

    @property
    def image_link_failover(self) -> str:
        if self.image_link:
            return self.image_link
        return f"https://pictures.abebooks.com/isbn/{self.isbn}-nl-300.jpg"

    def has_purchase_info(self) -> bool:
        return bool(self.purchase_date and self.purchase_price)

    def tags(self):
        if not self.description:
            return []
        return parse_tags(self.description)

    def latest_review_date(self):
        latest_review = self.reviews.first()  # First because of ordering by -date_read
        return latest_review.date_read if latest_review else None

    def average_rating(self):
        reviews_with_rating = self.reviews.filter(rating__isnull=False)
        if not reviews_with_rating.exists():
            return None
        return sum(r.rating for r in reviews_with_rating) / reviews_with_rating.count()

    def is_read(self):
        return self.reviews.exists()


def parse_tags(text: str) -> list[str]:
    return re.findall(TAG_RE, text)


class ImageData(models.Model):
    book = models.OneToOneField(
        Book,
        primary_key=True,
        related_name="book_image",
        on_delete=models.CASCADE,
    )

    original_image_blob = models.BinaryField()
    thumbnail_image_blob = models.BinaryField(null=True, blank=True)

    def __str__(self):
        return f"ImageData({self.book.id})"

    def save(self, *args, **kwargs):
        self.generate_thumbnail()
        super().save(*args, **kwargs)

    def generate_thumbnail(self):
        img = Image.open(io.BytesIO(self.original_image_blob))
        img.thumbnail(THUMBNAIL_BOX)
        img = img.convert("RGBA")

        background = Image.new("RGBA", img.size, (255, 255, 255))

        alpha_composite = Image.alpha_composite(background, img)
        img = alpha_composite.convert("RGB")

        thumb_io = io.BytesIO()
        img.save(thumb_io, format="JPEG")
        self.thumbnail_image_blob = thumb_io.getvalue()


class Review(models.Model):
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="reviews")
    date_read = models.DateField()
    rating = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    review = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date_read"]
        indexes = [
            models.Index(fields=["book", "-date_read"]),
            models.Index(fields=["date_read"]),
        ]

    def __str__(self):
        return f"{self.book.title} - {self.date_read}"


class BookEmbedding(models.Model):
    book = models.OneToOneField(
        Book, on_delete=models.CASCADE, related_name="embedding"
    )
    embedding_vector = models.JSONField()  # Store X-dim array
    model_version = models.CharField(max_length=50)  # Track embedding model used
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["book"]),
            models.Index(fields=["model_version"]),
        ]

    def __str__(self):
        return f"Embedding for {self.book.title}"


class BookRecommendation(models.Model):
    source_book = models.ForeignKey(
        Book, on_delete=models.CASCADE, related_name="generated_recommendations"
    )
    recommended_book = models.ForeignKey(
        Book, on_delete=models.CASCADE, related_name="recommendations"
    )
    similarity_score = models.FloatField()
    recommendation_type = models.CharField(
        max_length=50
    )  # 'semantic', 'author', 'genre'
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ["source_book", "recommended_book"]
        indexes = [
            models.Index(fields=["source_book", "-similarity_score"]),
            models.Index(fields=["recommended_book"]),
        ]

    def __str__(self):
        return f"{self.source_book.title} -> {self.recommended_book.title} ({self.similarity_score:.3f})"
