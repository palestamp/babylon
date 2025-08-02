from __future__ import annotations

from django.contrib import admin
from django.http import HttpRequest
from django.contrib import messages
from django.db.models import Count
from django.utils.html import format_html

from .models import SavedSearch, FoundItem


class FoundItemInline(admin.TabularInline):
    """Inline display of Found items for SavedSearch admin."""

    model = FoundItem
    readonly_fields = (
        "source_item_id",
        "title",
        "price",
        "url_link",
        "scraped_at",
        "age_display",
    )
    fields = (
        "source_item_id",
        "title",
        "price",
        "url_link",
        "scraped_at",
        "age_display",
    )
    extra = 0
    can_delete = False

    def url_link(self, obj: FoundItem) -> str:
        """Display clickable URL link."""
        if obj.url:
            return format_html('<a href="{}" target="_blank">View Item</a>', obj.url)
        return "-"

    def age_display(self, obj: FoundItem) -> str:
        """Display item age in human readable format."""
        return f"{obj.age_hours}h ago"


@admin.register(SavedSearch)
class SavedSearchAdmin(admin.ModelAdmin):
    """Admin interface for SavedSearch model."""

    list_display = (
        "search_query_truncated",
        "is_active",
        "next_execution",
        "last_success",
        "error_count",
        "items_count",
        "created_at",
    )
    list_filter = ("is_active", "created_at", "last_success")
    search_fields = ("search_query",)
    readonly_fields = (
        "created_at",
        "updated_at",
        "last_success",
        "items_count_display",
    )
    fieldsets = (
        ("Search Configuration", {"fields": ("search_query", "is_active")}),
        (
            "Scheduling",
            {"fields": ("next_execution", "execution_interval", "last_success")},
        ),
        (
            "Status",
            {
                "fields": (
                    "error_count",
                    "items_count_display",
                    "created_at",
                    "updated_at",
                )
            },
        ),
    )
    inlines = [FoundItemInline]

    actions = ["execute_searches", "reset_error_counts", "deactivate_searches"]

    def search_query_truncated(self, obj: SavedSearch) -> str:
        """Display truncated search query."""
        return (
            f"{obj.search_query[:50]}..."
            if len(obj.search_query) > 50
            else obj.search_query
        )

    search_query_truncated.short_description = "Search Query"

    def items_count(self, obj: SavedSearch) -> int:
        """Display count of items found."""
        return obj.items.count()

    items_count.short_description = "Items Found"

    def items_count_display(self, obj: SavedSearch) -> str:
        """Display items count for readonly field."""
        return str(obj.items.count())

    items_count_display.short_description = "Items Found"

    def get_queryset(self, request: HttpRequest):
        """Optimize queryset with item counts."""
        queryset = super().get_queryset(request)
        return queryset.annotate(items_count=Count("items"))

    # def execute_searches(self, request: HttpRequest, queryset) -> None:
    #     """Custom admin action to execute selected searches."""
    #     scraper = FoundScraper()
    #     executed_count = 0
    #     error_count = 0

    #     for search in queryset:
    #         try:
    #             if not search.is_active:
    #                 continue

    #             # Execute the search
    #             html = scraper.execute_search(search.search_query)
    #             if html:
    #                 results = scraper.parse_results(html)
    #                 stored_count = scraper.store_results(search, results)
    #                 search.update_next_execution()
    #                 executed_count += 1
    #                 messages.success(
    #                     request,
    #                     f"Executed '{search.search_query}' - found {stored_count} items"
    #                 )
    #             else:
    #                 search.increment_error_count()
    #                 error_count += 1
    #                 messages.warning(
    #                     request,
    #                     f"Failed to execute '{search.search_query}'"
    #                 )
    #         except Exception as e:
    #             search.increment_error_count()
    #             error_count += 1
    #             messages.error(
    #                 request,
    #                 f"Error executing '{search.search_query}': {str(e)}"
    #             )

    #     if executed_count > 0:
    #         messages.success(request, f"Successfully executed {executed_count} searches")
    #     if error_count > 0:
    #         messages.warning(request, f"Failed to execute {error_count} searches")

    # execute_searches.short_description = "Execute selected searches"

    def reset_error_counts(self, request: HttpRequest, queryset) -> None:
        """Reset error counts for selected searches."""
        updated = queryset.update(error_count=0)
        messages.success(request, f"Reset error counts for {updated} searches")

    reset_error_counts.short_description = "Reset error counts"

    def deactivate_searches(self, request: HttpRequest, queryset) -> None:
        """Deactivate selected searches."""
        updated = queryset.update(is_active=False)
        messages.success(request, f"Deactivated {updated} searches")

    deactivate_searches.short_description = "Deactivate selected searches"


@admin.register(FoundItem)
class FoundItemAdmin(admin.ModelAdmin):
    """Admin interface for FoundItem model."""

    list_display = (
        "title_truncated",
        "price",
        "search",
        "url_link",
        "scraped_at",
    )
    list_filter = ("search", "scraped_at")
    search_fields = ("title",)
    readonly_fields = ("source_item_id", "scraped_at", "url_link", "image_link")
    fieldsets = (
        (
            "Item Information",
            {"fields": ("title", "price", "source_item_id", "url_link")},
        ),
        ("Details", {"fields": ("image_link",)}),
        ("Metadata", {"fields": ("search", "scraped_at")}),
    )

    def title_truncated(self, obj: FoundItem) -> str:
        """Display truncated title."""
        return f"{obj.title[:50]}..." if len(obj.title) > 50 else obj.title

    title_truncated.short_description = "Title"

    def url_link(self, obj: FoundItem) -> str:
        """Display clickable URL link."""
        if obj.url:
            return format_html(
                '<a href="{}" target="_blank">View on Found</a>', obj.url
            )
        return "-"

    url_link.short_description = "Found Link"

    def image_link(self, obj: FoundItem) -> str:
        """Display clickable image link."""
        if obj.image_url:
            return format_html(
                '<a href="{}" target="_blank">View Image</a>', obj.image_url
            )
        return "-"

    image_link.short_description = "Image Link"
