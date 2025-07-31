from __future__ import annotations

import typing as t
import logging
from datetime import timedelta

from django.db import models
from django.utils import timezone
from django.core.validators import MinValueValidator

logger = logging.getLogger(__name__)


class SavedSearchManager(models.Manager):
    """Custom manager for querying due searches."""

    def get_queryset(self):
        """Return searches that are due for execution."""
        return (
            super()
            .get_queryset()
            .filter(is_active=True, next_execution__lte=timezone.now())
            .order_by("next_execution")
        )


class SavedSearch(models.Model):
    """
    Represents a saved Vinted search query for scheduled execution.

    The search_query field stores the Vinted search as a string as required.
    """

    search_query = models.TextField(
        help_text="Vinted search query as string (e.g., 'nike shoes size 42')"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    next_execution = models.DateTimeField(
        help_text="When this search should next be executed"
    )
    is_active = models.BooleanField(
        default=True, help_text="Whether this search is active and should be executed"
    )
    execution_interval = models.DurationField(
        default=timedelta(hours=24),
        help_text="How often this search should be executed",
    )
    last_success = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this search was last successfully executed",
    )
    error_count = models.PositiveIntegerField(
        default=0, help_text="Number of consecutive errors for this search"
    )

    # Custom managers
    objects = models.Manager()
    due = SavedSearchManager()

    class Meta:
        indexes = [
            models.Index(fields=["is_active", "next_execution"]),
            models.Index(fields=["created_at"]),
        ]
        verbose_name = "Saved Search"
        verbose_name_plural = "Saved Searches"

    def queries(self) -> t.List[str]:
        if "{english}" in self.search_query:
            out = []
            for english_search_token in [
                "english",
                "engels",
                "ingles",
                "anglais",
                "inglese",
            ]:
                out.append(self.search_query.replace("{english}", english_search_token))
            return out

        if "{russian}" in self.search_query:
            out = []
            for english_search_token in [
                "russian",
                "russisch",
                "ruso",
                "russe",
                "russo",
            ]:
                out.append(self.search_query.replace("{russian}", english_search_token))
            return out

        return [self.search_query]

    def __str__(self) -> str:
        return f"Search: {self.search_query[:50]}..."

    def save(self, *args, **kwargs) -> None:
        """Override save to set initial next_execution if not provided."""
        if not self.next_execution:
            self.next_execution = timezone.now()
        super().save(*args, **kwargs)

    def update_next_execution(self) -> None:
        """Update the next execution time based on the interval."""
        self.next_execution = timezone.now() + self.execution_interval
        self.last_success = timezone.now()
        self.error_count = 0  # Reset error count on success
        self.save()

    def increment_error_count(self) -> None:
        """Increment error count and adjust next execution."""
        self.error_count += 1
        # Exponential backoff: delay execution based on error count
        delay_multiplier = min(2**self.error_count, 24)  # Max 24 hours
        delay = timedelta(hours=delay_multiplier)
        self.next_execution = timezone.now() + delay
        self.save()


class VintedItem(models.Model):
    """
    Represents a scraped item from Vinted.
    """

    search = models.ForeignKey(
        SavedSearch,
        on_delete=models.CASCADE,
        related_name="items",
        help_text="The search that found this item",
    )
    vinted_id = models.CharField(
        max_length=100,
        unique=True,
        help_text="Unique Vinted item ID to prevent duplicates",
    )
    title = models.CharField(max_length=500, help_text="Item title from Vinted")
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text="Item price in euros",
    )
    url = models.URLField(help_text="Direct URL to the Vinted item")
    image_url = models.URLField(
        null=True, blank=True, help_text="URL of the item's main image"
    )
    scraped_at = models.DateTimeField(
        auto_now_add=True, help_text="When this item was scraped"
    )

    class Meta:
        indexes = [
            models.Index(fields=["search", "-scraped_at"]),
            models.Index(fields=["vinted_id"]),
            models.Index(fields=["price"]),
        ]
        verbose_name = "Vinted Item"
        verbose_name_plural = "Vinted Items"

    def __str__(self) -> str:
        return f"{self.title} - €{self.price}"

    @property
    def age_hours(self) -> int:
        """Return the age of this item in hours."""
        if self.scraped_at:
            return int((timezone.now() - self.scraped_at).total_seconds() / 3600)
        return 0
