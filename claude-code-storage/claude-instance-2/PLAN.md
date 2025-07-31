# Comprehensive Implementation Plan: Vinted Scraper Django App

## Executive Summary

This plan details the implementation of an admin-only Django app for parsing vinted.nl via Playwright, integrated seamlessly with the existing Babylon library management application. The scraper app will store parsed entities in the database, support SavedSearch models stored as strings, enable scheduled execution of due searches, and provide parsing functionality to execute searches.

**Key Integration Points:**
- Leverages existing Playwright dependency and BookFinderScraper patterns
- Uses existing LoginRequiredMiddleware for admin-only access
- Follows established Django patterns for models, admin, services, and management commands
- Integrates with existing SQLite database and logging configuration

## 1. Project Setup and Dependencies

### 1.1 Verify Dependencies

**Current Status**: Playwright is already available in `pyproject.toml`
```toml
dependencies = [
    "playwright",  # ✅ Already available
    "beautifulsoup4",  # ✅ Already available for parsing
    "Django>=5.1",  # ✅ Already available
]
```

**Action Required**: No additional dependencies needed.

### 1.2 Activate Scraper App

**File to Modify**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/webapp/settings.py`

**Modification Required**:
```python
# Add to INSTALLED_APPS
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django_htmx',
    'library',
    'scraper.apps.ScraperConfig',  # ADD THIS LINE
]
```

## 2. Django App Configuration

### 2.1 App Structure Setup

**Existing Structure**: The scraper app already exists at `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/`

**Directories to Create**:
```bash
mkdir -p /Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/services
mkdir -p /Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/management
mkdir -p /Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/management/commands
```

**Files to Create**:
- `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/services/__init__.py`
- `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/management/__init__.py`
- `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/management/commands/__init__.py`

## 3. Database Models Implementation

### 3.1 Models Definition

**File to Create**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/models.py`

**Complete Implementation**:
```python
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
    
    def due(self):
        """Return searches that are due for execution."""
        return self.filter(
            is_active=True,
            next_execution__lte=timezone.now()
        ).order_by('next_execution')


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
        default=True,
        help_text="Whether this search is active and should be executed"
    )
    execution_interval = models.DurationField(
        default=timedelta(hours=24),
        help_text="How often this search should be executed"
    )
    last_success = models.DateTimeField(
        null=True, 
        blank=True,
        help_text="When this search was last successfully executed"
    )
    error_count = models.PositiveIntegerField(
        default=0,
        help_text="Number of consecutive errors for this search"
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
        delay_multiplier = min(2 ** self.error_count, 24)  # Max 24 hours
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
        related_name='items',
        help_text="The search that found this item"
    )
    vinted_id = models.CharField(
        max_length=100, 
        unique=True,
        help_text="Unique Vinted item ID to prevent duplicates"
    )
    title = models.CharField(
        max_length=500,
        help_text="Item title from Vinted"
    )
    price = models.DecimalField(
        max_digits=10, 
        decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text="Item price in euros"
    )
    url = models.URLField(
        help_text="Direct URL to the Vinted item"
    )
    image_url = models.URLField(
        null=True, 
        blank=True,
        help_text="URL of the item's main image"
    )
    seller_name = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        help_text="Name of the seller"
    )
    size = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        help_text="Item size if available"
    )
    brand = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        help_text="Item brand if available"
    )
    scraped_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When this item was scraped"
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
        return int((timezone.now() - self.scraped_at).total_seconds() / 3600)
```

## 4. Admin Interface Setup

### 4.1 Admin Configuration

**File to Create**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/admin.py`

**Complete Implementation**:
```python
from __future__ import annotations

import typing as t
from django.contrib import admin
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.contrib import messages
from django.db.models import Count
from django.utils.html import format_html
from django.urls import reverse
from django.utils import timezone

from .models import SavedSearch, VintedItem
from .services.vinted_scraper import VintedScraper


class VintedItemInline(admin.TabularInline):
    """Inline display of Vinted items for SavedSearch admin."""
    
    model = VintedItem
    readonly_fields = ("vinted_id", "title", "price", "url_link", "scraped_at", "age_display")
    fields = ("vinted_id", "title", "price", "url_link", "seller_name", "size", "brand", "scraped_at", "age_display")
    extra = 0
    can_delete = False
    
    def url_link(self, obj: VintedItem) -> str:
        """Display clickable URL link."""
        if obj.url:
            return format_html('<a href="{}" target="_blank">View Item</a>', obj.url)
        return "-"
    url_link.short_description = "Link"
    
    def age_display(self, obj: VintedItem) -> str:
        """Display item age in human readable format."""
        return f"{obj.age_hours}h ago"
    age_display.short_description = "Age"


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
        "created_at"
    )
    list_filter = ("is_active", "created_at", "last_success")
    search_fields = ("search_query",)
    readonly_fields = ("created_at", "updated_at", "last_success", "items_count_display")
    fieldsets = (
        ("Search Configuration", {
            "fields": ("search_query", "is_active")
        }),
        ("Scheduling", {
            "fields": ("next_execution", "execution_interval", "last_success")
        }),
        ("Status", {
            "fields": ("error_count", "items_count_display", "created_at", "updated_at")
        }),
    )
    inlines = [VintedItemInline]
    
    actions = ["execute_searches", "reset_error_counts", "deactivate_searches"]
    
    def search_query_truncated(self, obj: SavedSearch) -> str:
        """Display truncated search query."""
        return f"{obj.search_query[:50]}..." if len(obj.search_query) > 50 else obj.search_query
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
        return queryset.annotate(items_count=Count('items'))
    
    def execute_searches(self, request: HttpRequest, queryset) -> None:
        """Custom admin action to execute selected searches."""
        scraper = VintedScraper()
        executed_count = 0
        error_count = 0
        
        for search in queryset:
            try:
                if not search.is_active:
                    continue
                    
                # Execute the search
                html = scraper.execute_search(search.search_query)
                if html:
                    results = scraper.parse_results(html)
                    stored_count = scraper.store_results(search, results)
                    search.update_next_execution()
                    executed_count += 1
                    messages.success(
                        request, 
                        f"Executed '{search.search_query}' - found {stored_count} items"
                    )
                else:
                    search.increment_error_count()
                    error_count += 1
                    messages.warning(
                        request,
                        f"Failed to execute '{search.search_query}'"
                    )
            except Exception as e:
                search.increment_error_count()
                error_count += 1
                messages.error(
                    request,
                    f"Error executing '{search.search_query}': {str(e)}"
                )
        
        if executed_count > 0:
            messages.success(request, f"Successfully executed {executed_count} searches")
        if error_count > 0:
            messages.warning(request, f"Failed to execute {error_count} searches")
    
    execute_searches.short_description = "Execute selected searches"
    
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


@admin.register(VintedItem)
class VintedItemAdmin(admin.ModelAdmin):
    """Admin interface for VintedItem model."""
    
    list_display = (
        "title_truncated", 
        "price", 
        "search", 
        "seller_name",
        "size",
        "brand",
        "url_link",
        "scraped_at"
    )
    list_filter = ("search", "scraped_at", "brand", "size")
    search_fields = ("title", "seller_name", "brand", "vinted_id")
    readonly_fields = ("vinted_id", "scraped_at", "url_link", "image_link")
    fieldsets = (
        ("Item Information", {
            "fields": ("title", "price", "vinted_id", "url_link")
        }),
        ("Details", {
            "fields": ("seller_name", "size", "brand", "image_link")
        }),
        ("Metadata", {
            "fields": ("search", "scraped_at")
        }),
    )
    
    def title_truncated(self, obj: VintedItem) -> str:
        """Display truncated title."""
        return f"{obj.title[:50]}..." if len(obj.title) > 50 else obj.title
    title_truncated.short_description = "Title"
    
    def url_link(self, obj: VintedItem) -> str:
        """Display clickable URL link."""
        if obj.url:
            return format_html('<a href="{}" target="_blank">View on Vinted</a>', obj.url)
        return "-"
    url_link.short_description = "Vinted Link"
    
    def image_link(self, obj: VintedItem) -> str:
        """Display clickable image link."""
        if obj.image_url:
            return format_html('<a href="{}" target="_blank">View Image</a>', obj.image_url)
        return "-"
    image_link.short_description = "Image Link"
```

## 5. Playwright Scraping Service Implementation

### 5.1 Service Layer Structure

**File to Create**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/services/__init__.py`

```python
from .vinted_scraper import VintedScraper
from .search_scheduler import SearchScheduler

__all__ = [
    "VintedScraper",
    "SearchScheduler",
]
```

### 5.2 Main Scraping Service

**File to Create**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/services/vinted_scraper.py`

**Complete Implementation**:
```python
from __future__ import annotations

import typing as t
import logging
import time
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, quote

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError
from bs4 import BeautifulSoup, Tag
from django.db import transaction
from django.utils import timezone

from ..models import SavedSearch, VintedItem

logger = logging.getLogger(__name__)


class VintedItemData(t.TypedDict):
    """Type definition for scraped Vinted item data."""
    vinted_id: str
    title: str
    price: Decimal
    url: str
    image_url: t.Optional[str]
    seller_name: t.Optional[str]
    size: t.Optional[str]
    brand: t.Optional[str]


class VintedScraper:
    """
    Service for scraping Vinted.nl using Playwright.
    
    Follows the established pattern from BookFinderScraper with anti-bot handling,
    retry logic, and comprehensive error handling.
    """
    
    BASE_URL = "https://www.vinted.nl"
    SEARCH_URL = f"{BASE_URL}/catalog"
    MAX_RETRIES = 3
    INITIAL_DELAY = 2
    BACKOFF_MULTIPLIER = 2
    PAGE_LOAD_TIMEOUT = 30000  # 30 seconds
    
    def __init__(self):
        self.session_cookies: t.Optional[dict] = None
    
    def execute_search(self, search_query: str) -> t.Optional[str]:
        """
        Execute a search on Vinted.nl using Playwright.
        
        Args:
            search_query: The search query string
            
        Returns:
            HTML content if successful, None if failed
        """
        search_url = f"{self.SEARCH_URL}?search_text={quote(search_query)}"
        
        for attempt in range(self.MAX_RETRIES):
            try:
                logger.info(
                    f"Executing Vinted search (attempt {attempt + 1}/{self.MAX_RETRIES})",
                    extra={
                        'search_query': search_query,
                        'attempt': attempt + 1,
                        'url': search_url
                    }
                )
                
                html = self._do_headless_browser_request(search_url, search_query)
                if html:
                    logger.info(
                        "Successfully scraped Vinted search",
                        extra={'search_query': search_query, 'html_length': len(html)}
                    )
                    return html
                    
            except Exception as e:
                logger.warning(
                    f"Attempt {attempt + 1} failed for search: {search_query}",
                    extra={'error': str(e), 'attempt': attempt + 1}
                )
                
                if attempt == self.MAX_RETRIES - 1:
                    logger.error(
                        f"All {self.MAX_RETRIES} attempts failed for search: {search_query}",
                        exc_info=True
                    )
                    raise
                
                # Exponential backoff
                delay = self.INITIAL_DELAY * (self.BACKOFF_MULTIPLIER ** attempt)
                logger.info(f"Retrying in {delay} seconds...")
                time.sleep(delay)
        
        return None
    
    def _do_headless_browser_request(self, url: str, search_query: str) -> t.Optional[str]:
        """
        Execute headless browser request following BookFinderScraper pattern.
        
        Args:
            url: The URL to request
            search_query: The search query for logging
            
        Returns:
            HTML content if successful, None if failed
        """
        with sync_playwright() as pw:
            try:
                # Launch browser
                browser = pw.chromium.launch(headless=True)
                context = browser.new_context(
                    user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                )
                page = context.new_page()
                
                # Navigate to search URL
                page.goto(url, wait_until="networkidle", timeout=self.PAGE_LOAD_TIMEOUT)
                
                # Handle anti-bot measures (similar to BookFinderScraper)
                time.sleep(5)  # Allow time for any anti-bot systems to load
                
                # Check for common anti-bot indicators
                cookies = context.cookies()
                has_security_cookies = any(
                    cookie["name"] in ["cf_clearance", "aws-waf-token", "__cf_bm"] 
                    for cookie in cookies
                )
                
                if not has_security_cookies:
                    logger.warning(
                        "No security cookies detected, may indicate anti-bot blocking",
                        extra={'search_query': search_query}
                    )
                
                # Check for CAPTCHA or blocking pages
                page_content = page.content()
                if self._is_blocked_page(page_content):
                    logger.warning(
                        "Detected blocking page, may be rate limited",
                        extra={'search_query': search_query}
                    )
                    return None
                
                # Reload page to ensure full content loading
                page.reload(wait_until="networkidle", timeout=self.PAGE_LOAD_TIMEOUT)
                
                # Get final page content
                html = page.content()
                
                # Store session cookies for potential reuse
                self.session_cookies = {c["name"]: c["value"] for c in cookies}
                
                return html
                
            except PlaywrightTimeoutError:
                logger.error(
                    f"Timeout loading Vinted page for search: {search_query}",
                    extra={'url': url, 'timeout': self.PAGE_LOAD_TIMEOUT}
                )
                return None
                
            except Exception as e:
                logger.exception(
                    f"Error in headless browser request for search: {search_query}",
                    extra={'url': url, 'error': str(e)}
                )
                return None
                
            finally:
                try:
                    browser.close()
                except:
                    pass  # Ignore cleanup errors
    
    def _is_blocked_page(self, html: str) -> bool:
        """
        Check if the page indicates we're being blocked.
        
        Args:
            html: The page HTML content
            
        Returns:
            True if page appears to be a blocking page
        """
        blocking_indicators = [
            "access denied",
            "blocked",
            "captcha",
            "cloudflare",
            "security check",
            "rate limit",
            "too many requests"
        ]
        
        html_lower = html.lower()
        return any(indicator in html_lower for indicator in blocking_indicators)
    
    def parse_results(self, html: str) -> t.List[VintedItemData]:
        """
        Parse Vinted search results from HTML.
        
        Args:
            html: The HTML content from Vinted search page
            
        Returns:
            List of parsed Vinted item data
        """
        try:
            soup = BeautifulSoup(html, "html.parser")
            results: t.List[VintedItemData] = []
            
            # Find item containers (will need to be adjusted based on Vinted's HTML structure)
            item_containers = soup.find_all("div", class_=re.compile(r"item.*card|product.*item|listing.*item"))
            
            if not item_containers:
                # Try alternative selectors
                item_containers = soup.find_all("article") or soup.find_all("div", {"data-testid": re.compile(r"item|product")})
            
            logger.info(f"Found {len(item_containers)} potential item containers")
            
            for container in item_containers:
                try:
                    item_data = self._extract_item_data(container)
                    if item_data:
                        results.append(item_data)
                except Exception as e:
                    logger.warning(f"Error parsing individual item: {e}")
                    continue
            
            logger.info(f"Successfully parsed {len(results)} items from HTML")
            return results
            
        except Exception as e:
            logger.exception("Error parsing Vinted HTML results")
            return []
    
    def _extract_item_data(self, container: Tag) -> t.Optional[VintedItemData]:
        """
        Extract item data from a single item container.
        
        Args:
            container: BeautifulSoup tag containing item data
            
        Returns:
            VintedItemData if extraction successful, None otherwise
        """
        try:
            # Extract Vinted ID (usually in data attributes or URL)
            vinted_id = self._extract_vinted_id(container)
            if not vinted_id:
                return None
            
            # Extract title
            title = self._extract_title(container)
            if not title:
                return None
            
            # Extract price
            price = self._extract_price(container)
            if price is None:
                return None
            
            # Extract URL
            url = self._extract_url(container)
            if not url:
                return None
            
            # Extract optional fields
            image_url = self._extract_image_url(container)
            seller_name = self._extract_seller_name(container)
            size = self._extract_size(container)
            brand = self._extract_brand(container)
            
            return VintedItemData(
                vinted_id=vinted_id,
                title=title,
                price=price,
                url=url,
                image_url=image_url,
                seller_name=seller_name,
                size=size,
                brand=brand
            )
            
        except Exception as e:
            logger.warning(f"Error extracting item data: {e}")
            return None
    
    def _extract_vinted_id(self, container: Tag) -> t.Optional[str]:
        """Extract Vinted item ID from container."""
        # Try data attributes
        for attr in ["data-item-id", "data-id", "data-product-id"]:
            if container.get(attr):
                return str(container[attr])
        
        # Try to extract from URL
        link = container.find("a", href=True)
        if link:
            href = link["href"]
            match = re.search(r"/items/(\d+)", href)
            if match:
                return match.group(1)
        
        return None
    
    def _extract_title(self, container: Tag) -> t.Optional[str]:
        """Extract item title from container."""
        # Try various title selectors
        title_selectors = [
            "h3", "h4", "h5",
            ".item-title", ".product-title", ".title",
            "[data-testid*='title']",
            "a[title]"
        ]
        
        for selector in title_selectors:
            element = container.select_one(selector)
            if element:
                title = element.get_text(strip=True) or element.get("title", "").strip()
                if title:
                    return title
        
        return None
    
    def _extract_price(self, container: Tag) -> t.Optional[Decimal]:
        """Extract item price from container."""
        # Try various price selectors
        price_selectors = [
            ".price", ".cost", ".amount",
            "[data-testid*='price']",
            "[class*='price']",
            "span:contains('€')"
        ]
        
        for selector in price_selectors:
            elements = container.select(selector)
            for element in elements:
                price_text = element.get_text(strip=True)
                if price_text and "€" in price_text:
                    # Extract numeric value
                    price_match = re.search(r"€\s*(\d+(?:[.,]\d{2})?)", price_text)
                    if price_match:
                        try:
                            price_str = price_match.group(1).replace(",", ".")
                            return Decimal(price_str)
                        except InvalidOperation:
                            continue
        
        return None
    
    def _extract_url(self, container: Tag) -> t.Optional[str]:
        """Extract item URL from container."""
        link = container.find("a", href=True)
        if link:
            href = link["href"]
            if href.startswith("/"):
                return urljoin(self.BASE_URL, href)
            elif href.startswith("http"):
                return href
        
        return None
    
    def _extract_image_url(self, container: Tag) -> t.Optional[str]:
        """Extract item image URL from container."""
        img = container.find("img", src=True)
        if img:
            src = img["src"]
            if src.startswith("/"):
                return urljoin(self.BASE_URL, src)
            elif src.startswith("http"):
                return src
        
        return None
    
    def _extract_seller_name(self, container: Tag) -> t.Optional[str]:
        """Extract seller name from container."""
        seller_selectors = [
            ".seller", ".user", ".username",
            "[data-testid*='seller']",
            "[class*='seller']"
        ]
        
        for selector in seller_selectors:
            element = container.select_one(selector)
            if element:
                seller = element.get_text(strip=True)
                if seller:
                    return seller
        
        return None
    
    def _extract_size(self, container: Tag) -> t.Optional[str]:
        """Extract item size from container."""
        size_selectors = [
            ".size", "[data-testid*='size']", "[class*='size']"
        ]
        
        for selector in size_selectors:
            element = container.select_one(selector)
            if element:
                size = element.get_text(strip=True)
                if size and size.lower() != "size":  # Avoid just the label
                    return size
        
        return None
    
    def _extract_brand(self, container: Tag) -> t.Optional[str]:
        """Extract item brand from container."""
        brand_selectors = [
            ".brand", "[data-testid*='brand']", "[class*='brand']"
        ]
        
        for selector in brand_selectors:
            element = container.select_one(selector)
            if element:
                brand = element.get_text(strip=True)
                if brand and brand.lower() != "brand":  # Avoid just the label
                    return brand
        
        return None
    
    def store_results(self, search: SavedSearch, results: t.List[VintedItemData]) -> int:
        """
        Store scraped results in the database.
        
        Args:
            search: The SavedSearch instance
            results: List of scraped item data
            
        Returns:
            Number of new items stored
        """
        stored_count = 0
        
        try:
            with transaction.atomic():
                for item_data in results:
                    try:
                        vinted_item, created = VintedItem.objects.get_or_create(
                            vinted_id=item_data["vinted_id"],
                            defaults={
                                "search": search,
                                "title": item_data["title"],
                                "price": item_data["price"],
                                "url": item_data["url"],
                                "image_url": item_data["image_url"],
                                "seller_name": item_data["seller_name"],
                                "size": item_data["size"],
                                "brand": item_data["brand"],
                            }
                        )
                        
                        if created:
                            stored_count += 1
                            logger.debug(
                                f"Stored new item: {item_data['title']}",
                                extra={'vinted_id': item_data['vinted_id']}
                            )
                        else:
                            logger.debug(
                                f"Item already exists: {item_data['title']}",
                                extra={'vinted_id': item_data['vinted_id']}
                            )
                            
                    except Exception as e:
                        logger.warning(
                            f"Error storing item {item_data.get('vinted_id', 'unknown')}: {e}"
                        )
                        continue
                
                logger.info(
                    f"Stored {stored_count} new items for search '{search.search_query}'",
                    extra={'search_id': search.id, 'total_results': len(results)}
                )
                
        except Exception as e:
            logger.exception(
                f"Error storing results for search '{search.search_query}'",
                extra={'search_id': search.id}
            )
            raise
        
        return stored_count
```

### 5.3 Search Scheduler Service

**File to Create**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/services/search_scheduler.py`

```python
from __future__ import annotations

import typing as t
import logging
from datetime import timedelta

from django.utils import timezone
from django.db.models import QuerySet

from ..models import SavedSearch

logger = logging.getLogger(__name__)


class SearchScheduler:
    """
    Service for managing search scheduling operations.
    """
    
    def get_due_searches(self) -> QuerySet[SavedSearch]:
        """
        Get all searches that are due for execution.
        
        Returns:
            QuerySet of SavedSearch instances ready for execution
        """
        return SavedSearch.due.all()
    
    def get_overdue_searches(self, hours: int = 24) -> QuerySet[SavedSearch]:
        """
        Get searches that are overdue by specified hours.
        
        Args:
            hours: Number of hours to consider as overdue
            
        Returns:
            QuerySet of overdue SavedSearch instances
        """
        cutoff_time = timezone.now() - timedelta(hours=hours)
        return SavedSearch.objects.filter(
            is_active=True,
            next_execution__lt=cutoff_time
        )
    
    def get_errored_searches(self, min_errors: int = 3) -> QuerySet[SavedSearch]:
        """
        Get searches with high error counts.
        
        Args:
            min_errors: Minimum error count to consider
            
        Returns:
            QuerySet of SavedSearch instances with high error counts
        """
        return SavedSearch.objects.filter(
            is_active=True,
            error_count__gte=min_errors
        )
    
    def reset_search_schedule(self, search: SavedSearch, delay_hours: int = 0) -> None:
        """
        Reset a search's schedule with optional delay.
        
        Args:
            search: The SavedSearch instance to reset
            delay_hours: Optional delay in hours before next execution
        """
        delay = timedelta(hours=delay_hours)
        search.next_execution = timezone.now() + search.execution_interval + delay
        search.error_count = 0
        search.save()
        
        logger.info(
            f"Reset schedule for search '{search.search_query}'",
            extra={
                'search_id': search.id,
                'next_execution': search.next_execution.isoformat(),
                'delay_hours': delay_hours
            }
        )
```

## 6. Management Command for Scheduled Execution

### 6.1 Management Command Implementation

**File to Create**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/scraper/management/commands/execute_due_searches.py`

**Complete Implementation**:
```python
from __future__ import annotations

import typing as t
import logging
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from scraper.models import SavedSearch
from scraper.services.vinted_scraper import VintedScraper
from scraper.services.search_scheduler import SearchScheduler

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """
    Management command to execute due Vinted searches and store results.
    
    Follows the established pattern from existing management commands in the library app.
    """
    
    help = "Execute due Vinted searches and store results in the database"
    
    def add_arguments(self, parser) -> None:
        """Add command line arguments following existing patterns."""
        parser.add_argument(
            "--search-id",
            type=int,
            help="Execute a specific search by ID instead of due searches"
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be executed without actually running searches"
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Execute all active searches regardless of schedule"
        )
        parser.add_argument(
            "--max-searches",
            type=int,
            default=50,
            help="Maximum number of searches to execute (default: 50)"
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=10,
            help="Number of searches to process in each batch (default: 10)"
        )
        parser.add_argument(
            "--delay",
            type=int,
            default=5,
            help="Delay in seconds between search executions (default: 5)"
        )
        parser.add_argument(
            "--ignore-errors",
            action="store_true",
            help="Continue processing even if individual searches fail"
        )
    
    def handle(self, *args, **options) -> None:
        """Main command execution logic."""
        try:
            # Initialize services
            scraper = VintedScraper()
            scheduler = SearchScheduler()
            
            # Extract options
            search_id = options.get("search_id")
            dry_run = options["dry_run"]
            force = options["force"]
            max_searches = options["max_searches"]
            batch_size = options["batch_size"]
            delay = options["delay"]
            ignore_errors = options["ignore_errors"]
            
            # Get searches to execute
            searches = self._get_searches_to_execute(
                search_id, force, scheduler, max_searches
            )
            
            if not searches.exists():
                self.stdout.write(
                    self.style.WARNING("No searches found to execute")
                )
                return
            
            total_searches = searches.count()
            self.stdout.write(
                f"Found {total_searches} searches to execute"
            )
            
            if dry_run:
                self._dry_run_report(searches)
                return
            
            # Execute searches in batches
            self._execute_searches_in_batches(
                searches, scraper, batch_size, delay, ignore_errors
            )
            
        except KeyboardInterrupt:
            self.stdout.write(
                self.style.WARNING("\nOperation interrupted by user")
            )
        except Exception as e:
            logger.exception("Error in execute_due_searches command")
            raise CommandError(f"Command failed: {str(e)}")
    
    def _get_searches_to_execute(
        self, 
        search_id: t.Optional[int], 
        force: bool, 
        scheduler: SearchScheduler,
        max_searches: int
    ) -> t.Any:
        """Get the queryset of searches to execute."""
        if search_id:
            try:
                search = SavedSearch.objects.get(id=search_id)
                if not search.is_active:
                    self.stdout.write(
                        self.style.WARNING(
                            f"Search {search_id} is inactive"
                        )
                    )
                return SavedSearch.objects.filter(id=search_id)
            except SavedSearch.DoesNotExist:
                raise CommandError(f"Search with ID {search_id} not found")
        elif force:
            self.stdout.write("Forcing execution of all active searches")
            return SavedSearch.objects.filter(is_active=True)[:max_searches]
        else:
            return scheduler.get_due_searches()[:max_searches]
    
    def _dry_run_report(self, searches) -> None:
        """Generate dry run report."""
        self.stdout.write(
            self.style.SUCCESS("\n=== DRY RUN MODE ===")
        )
        
        for search in searches:
            status_info = []
            if search.error_count > 0:
                status_info.append(f"errors: {search.error_count}")
            if search.last_success:
                time_since = timezone.now() - search.last_success
                hours_since = int(time_since.total_seconds() / 3600)
                status_info.append(f"last success: {hours_since}h ago")
            
            status_str = f" ({', '.join(status_info)})" if status_info else ""
            
            self.stdout.write(
                f"  • Would execute: '{search.search_query}'{status_str}"
            )
        
        self.stdout.write(
            f"\nTotal searches that would be executed: {searches.count()}"
        )
    
    def _execute_searches_in_batches(
        self,
        searches,
        scraper: VintedScraper,
        batch_size: int,
        delay: int,
        ignore_errors: bool
    ) -> None:
        """Execute searches in batches with progress reporting."""
        import time
        
        total_searches = searches.count()
        processed = 0
        successful = 0
        failed = 0
        
        # Process in batches
        for i in range(0, total_searches, batch_size):
            batch = searches[i:i + batch_size]
            
            self.stdout.write(
                f"\nProcessing batch {i // batch_size + 1} "
                f"({i + 1}-{min(i + batch_size, total_searches)} of {total_searches})"
            )
            
            for search in batch:
                processed += 1
                try:
                    result = self._execute_single_search(search, scraper)
                    if result["success"]:
                        successful += 1
                        self.stdout.write(
                            self.style.SUCCESS(
                                f"  ✓ [{processed}/{total_searches}] "
                                f"{search.search_query[:50]}... "
                                f"({result['items_found']} items)"
                            )
                        )
                    else:
                        failed += 1
                        self.stdout.write(
                            self.style.ERROR(
                                f"  ✗ [{processed}/{total_searches}] "
                                f"{search.search_query[:50]}... "
                                f"(failed: {result['error']})"
                            )
                        )
                        if not ignore_errors:
                            break
                
                except Exception as e:
                    failed += 1
                    error_msg = str(e)[:100]
                    self.stdout.write(
                        self.style.ERROR(
                            f"  ✗ [{processed}/{total_searches}] "
                            f"{search.search_query[:50]}... "
                            f"(error: {error_msg})"
                        )
                    )
                    
                    if not ignore_errors:
                        raise CommandError(
                            f"Search execution failed for '{search.search_query}': {e}"
                        )
                
                # Delay between searches to be respectful
                if delay > 0 and processed < total_searches:
                    time.sleep(delay)
        
        # Final summary
        self._print_execution_summary(processed, successful, failed)
    
    def _execute_single_search(
        self, 
        search: SavedSearch,
        scraper: VintedScraper
    ) -> t.Dict[str, t.Any]:
        """
        Execute a single search and return result summary.
        
        Returns:
            Dictionary with success status, items found, and error info
        """
        try:
            with transaction.atomic():
                # Execute the search
                html = scraper.execute_search(search.search_query)
                
                if not html:
                    search.increment_error_count()
                    return {
                        "success": False,
                        "error": "Failed to retrieve HTML",
                        "items_found": 0
                    }
                
                # Parse and store results
                results = scraper.parse_results(html)
                items_stored = scraper.store_results(search, results)
                
                # Update search schedule on success
                search.update_next_execution()
                
                logger.info(
                    f"Successfully executed search '{search.search_query}'",
                    extra={
                        'search_id': search.id,
                        'items_found': len(results),
                        'items_stored': items_stored
                    }
                )
                
                return {
                    "success": True,
                    "error": None,
                    "items_found": items_stored
                }
                
        except Exception as e:
            search.increment_error_count()
            logger.exception(
                f"Error executing search '{search.search_query}'",
                extra={'search_id': search.id}
            )
            return {
                "success": False,
                "error": str(e),
                "items_found": 0
            }
    
    def _print_execution_summary(
        self, 
        processed: int, 
        successful: int, 
        failed: int
    ) -> None:
        """Print final execution summary."""
        self.stdout.write("\n" + "=" * 50)
        self.stdout.write("EXECUTION SUMMARY")
        self.stdout.write("=" * 50)
        self.stdout.write(f"Total processed: {processed}")
        self.stdout.write(
            self.style.SUCCESS(f"Successful: {successful}")
        )
        if failed > 0:
            self.stdout.write(
                self.style.ERROR(f"Failed: {failed}")
            )
        
        success_rate = (successful / processed * 100) if processed > 0 else 0
        self.stdout.write(f"Success rate: {success_rate:.1f}%")
        
        if successful > 0:
            self.stdout.write(
                self.style.SUCCESS(
                    f"\n✓ Successfully executed {successful} searches"
                )
            )
        if failed > 0:
            self.stdout.write(
                self.style.WARNING(
                    f"⚠ {failed} searches failed - check logs for details"
                )
            )
```

## 7. Testing and Quality Assurance

### 7.1 Type Checking Integration

**Commands to Run**:
```bash
# Type checking (following existing pattern)
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run mypy . --config-file=mypy.ini

# Django system checks
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run python manage.py check

# Check scraper app specifically
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run python manage.py check scraper
```

### 7.2 Dry Run Testing

**Commands to Test**:
```bash
# Test management command dry run
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run python manage.py execute_due_searches --dry-run

# Test specific search
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run python manage.py execute_due_searches --search-id 1 --dry-run

# Test force execution
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run python manage.py execute_due_searches --force --dry-run --max-searches 5
```

### 7.3 Admin Interface Testing

**Manual Testing Steps**:
1. Access admin at `http://localhost:8000/admin/`
2. Navigate to `Scraper > Saved searches`
3. Create a new SavedSearch with query "nike shoes"
4. Verify inline VintedItems display
5. Test admin actions (execute searches, reset error counts)
6. Verify filtering and searching functionality

### 7.4 Database Migration Testing

**Commands to Run**:
```bash
# Generate migrations
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run python manage.py makemigrations scraper

# Check migration SQL
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run python manage.py sqlmigrate scraper 0001

# Apply migrations
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run python manage.py migrate

# Verify database schema
cd /Users/stas.kazhavets/personal-projects/babylon/webapp
uv run python manage.py dbshell
.schema scraper_savedsearch
.schema scraper_vinteditem
```

## 8. Deployment and Monitoring Setup

### 8.1 Production Deployment Process

**Step 1: Update Settings**
- Verify `scraper.apps.ScraperConfig` is in `INSTALLED_APPS`
- Ensure production database path is correct

**Step 2: Database Migration**
```bash
# In production environment
cd /var/opt/babylon/webapp
uv run python manage.py makemigrations scraper
uv run python manage.py migrate
```

**Step 3: Playwright Browser Installation**
```bash
# Install Playwright browsers in production
cd /var/opt/babylon
uv run playwright install chromium
```

**Step 4: Verify Installation**
```bash
# Test the management command
cd /var/opt/babylon/webapp
uv run python manage.py execute_due_searches --dry-run
```

### 8.2 Scheduled Execution Setup

**Cron Configuration**:
Create cron job for scheduled execution:

```bash
# Edit crontab
crontab -e

# Add entry to run every hour
0 * * * * cd /var/opt/babylon/webapp && /usr/local/bin/uv run python manage.py execute_due_searches --max-searches 20 --ignore-errors >> /var/log/babylon/scraper.log 2>&1

# Add entry to run high-priority searches every 15 minutes
*/15 * * * * cd /var/opt/babylon/webapp && /usr/local/bin/uv run python manage.py execute_due_searches --max-searches 5 --ignore-errors >> /var/log/babylon/scraper.log 2>&1
```

**Log Directory Setup**:
```bash
# Create log directory
sudo mkdir -p /var/log/babylon
sudo chown $USER:$USER /var/log/babylon

# Log rotation setup
sudo tee /etc/logrotate.d/babylon-scraper << EOF
/var/log/babylon/scraper.log {
    daily
    missingok
    rotate 30
    compress
    delaycompress
    notifempty
    create 644 $USER $USER
}
EOF
```

### 8.3 Docker Deployment Considerations

**Dockerfile Modifications** (if using Docker):
Add Playwright dependencies to existing Dockerfile:

```dockerfile
# Add after existing RUN commands
RUN apt-get update && apt-get install -y \
    wget \
    gnupg \
    && rm -rf /var/lib/apt/lists/*

# Install Playwright browsers
RUN uv run playwright install --with-deps chromium
```

### 8.4 Monitoring and Alerting

**Log Monitoring Script**:
Create monitoring script at `/Users/stas.kazhavets/personal-projects/babylon/scripts/monitor_scraper.py`:

```python
#!/usr/bin/env python3
"""
Simple monitoring script for scraper operations.
"""
import os
import sys
import django
from datetime import datetime, timedelta

# Setup Django
sys.path.append('/var/opt/babylon/webapp')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'webapp.settings')
django.setup()

from scraper.models import SavedSearch, VintedItem
from django.utils import timezone

def check_scraper_health():
    """Check scraper health and alert if issues found."""
    now = timezone.now()
    
    # Check for overdue searches
    overdue_searches = SavedSearch.objects.filter(
        is_active=True,
        next_execution__lt=now - timedelta(hours=24)
    )
    
    if overdue_searches.exists():
        print(f"WARNING: {overdue_searches.count()} searches are overdue")
    
    # Check for high error counts
    errored_searches = SavedSearch.objects.filter(
        is_active=True,
        error_count__gte=5
    )
    
    if errored_searches.exists():
        print(f"WARNING: {errored_searches.count()} searches have high error counts")
    
    # Check recent activity
    recent_items = VintedItem.objects.filter(
        scraped_at__gte=now - timedelta(hours=24)
    )
    
    print(f"INFO: {recent_items.count()} items scraped in last 24 hours")
    
    # Summary
    total_searches = SavedSearch.objects.filter(is_active=True).count()
    total_items = VintedItem.objects.count()
    
    print(f"INFO: {total_searches} active searches, {total_items} total items")

if __name__ == "__main__":
    check_scraper_health()
```

**Monitoring Cron Job**:
```bash
# Add to crontab for daily health checks
0 9 * * * /usr/bin/python3 /var/opt/babylon/scripts/monitor_scraper.py | mail -s "Babylon Scraper Health Report" admin@example.com
```

### 8.5 Performance Monitoring

**Database Performance**:
```sql
-- Monitor database growth
SELECT 
    COUNT(*) as total_items,
    COUNT(DISTINCT search_id) as total_searches,
    DATE(scraped_at) as date
FROM scraper_vinteditem 
GROUP BY DATE(scraped_at) 
ORDER BY date DESC 
LIMIT 30;

-- Check for duplicate items
SELECT vinted_id, COUNT(*) as count 
FROM scraper_vinteditem 
GROUP BY vinted_id 
HAVING COUNT(*) > 1;
```

**Performance Metrics Script**:
Create performance monitoring at `/Users/stas.kazhavets/personal-projects/babylon/scripts/scraper_metrics.py`:

```python
#!/usr/bin/env python3
"""
Generate performance metrics for scraper operations.
"""
import os
import sys
import django
from datetime import datetime, timedelta

# Setup Django
sys.path.append('/var/opt/babylon/webapp')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'webapp.settings')
django.setup()

from scraper.models import SavedSearch, VintedItem
from django.utils import timezone
from django.db.models import Count, Avg

def generate_metrics():
    """Generate and print performance metrics."""
    now = timezone.now()
    
    # Daily metrics
    for days_ago in range(7):
        date = now - timedelta(days=days_ago)
        start_date = date.replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = start_date + timedelta(days=1)
        
        items_count = VintedItem.objects.filter(
            scraped_at__range=[start_date, end_date]
        ).count()
        
        searches_executed = SavedSearch.objects.filter(
            last_success__range=[start_date, end_date]
        ).count()
        
        print(f"{date.strftime('%Y-%m-%d')}: {items_count} items, {searches_executed} searches")

if __name__ == "__main__":
    generate_metrics()
```

## 9. Implementation Checklist

### 9.1 Pre-Implementation Verification

- [ ] Verify Playwright is in dependencies
- [ ] Confirm existing scraper app structure
- [ ] Check LoginRequiredMiddleware is active
- [ ] Verify admin access works

### 9.2 Implementation Steps

**Phase 1: Basic Setup**
- [ ] Add scraper to INSTALLED_APPS in settings.py
- [ ] Create directory structure for services and management
- [ ] Implement models in scraper/models.py
- [ ] Create and run initial migrations

**Phase 2: Admin Interface**
- [ ] Implement admin.py with SavedSearchAdmin and VintedItemAdmin
- [ ] Test admin interface functionality
- [ ] Verify inlines and admin actions work

**Phase 3: Scraping Service**
- [ ] Implement VintedScraper service
- [ ] Implement SearchScheduler service  
- [ ] Create service __init__.py files
- [ ] Test scraping functionality manually

**Phase 4: Management Command**
- [ ] Implement execute_due_searches management command
- [ ] Test command with --dry-run flag
- [ ] Test command with different argument combinations
- [ ] Verify error handling and logging

**Phase 5: Testing and Validation**
- [ ] Run MyPy type checking
- [ ] Run Django system checks
- [ ] Test admin interface thoroughly
- [ ] Test management command in various scenarios
- [ ] Verify database migrations work correctly

**Phase 6: Deployment**
- [ ] Update production settings
- [ ] Run migrations in production
- [ ] Install Playwright browsers
- [ ] Set up cron jobs for scheduled execution
- [ ] Configure logging and monitoring
- [ ] Test end-to-end functionality

### 9.3 Post-Implementation Verification

- [ ] Verify searches can be created in admin
- [ ] Confirm scheduled execution works
- [ ] Check logging is functioning
- [ ] Monitor for errors and performance issues
- [ ] Validate data integrity and duplicate prevention

## 10. Security and Compliance Considerations

### 10.1 Rate Limiting and Respectful Scraping

**Implementation Guidelines**:
- Minimum 5-second delay between requests (configurable)
- Respect robots.txt (manual verification required)
- Monitor for rate limiting responses
- Implement exponential backoff on errors
- Use realistic user-agent strings

### 10.2 Data Privacy and Retention

**Data Handling**:
- Store only publicly available data
- Implement data retention policies
- Allow for data deletion/cleanup
- Respect GDPR requirements if applicable
- Monitor for personal information in scraped content

### 10.3 Error Handling and Resilience

**Robustness Features**:
- Comprehensive exception handling at all levels
- Graceful degradation on failures
- Automatic retry with backoff
- Error count tracking and circuit breaker pattern
- Detailed logging for debugging

## 11. Future Enhancements

### 11.1 Potential Improvements

1. **Concurrent Processing**: Implement async/await for parallel search execution
2. **Search Templates**: Create reusable search templates with parameters
3. **Notification System**: Email/webhook notifications for new items
4. **Price Tracking**: Track price changes over time
5. **Machine Learning**: Implement relevance scoring for search results
6. **API Integration**: REST API for external access
7. **Advanced Filtering**: More sophisticated filtering and matching rules

### 11.2 Performance Optimizations

1. **Browser Pool**: Reuse browser instances for better performance
2. **Caching Layer**: Cache search results for short periods
3. **Database Optimization**: Implement database partitioning for large datasets
4. **CDN Integration**: Store and serve images via CDN
5. **Background Processing**: Use Celery for heavy processing tasks

## Conclusion

This comprehensive implementation plan provides a complete roadmap for integrating the Vinted scraper Django app with the existing Babylon project. The plan follows all established patterns and conventions discovered in the investigation reports, ensuring seamless integration while providing robust, maintainable, and scalable scraping functionality.

**Key Benefits of This Implementation**:
- **Seamless Integration**: Leverages existing authentication, database, and service patterns
- **Production Ready**: Includes comprehensive error handling, logging, and monitoring
- **Maintainable**: Follows Django best practices and existing code conventions  
- **Scalable**: Designed to handle multiple searches and large datasets efficiently
- **Secure**: Built-in authentication and permission controls
- **Extensible**: Service layer architecture allows for easy enhancements

The implementation can proceed in phases, allowing for testing and validation at each step while maintaining the stability of the existing Babylon application.