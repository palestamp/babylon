# Django Codebase Investigation Report for Scraper App

## Executive Summary

This report analyzes the existing Django codebase in `/Users/stas.kazhavets/personal-projects/babylon/webapp` to understand current patterns, structure, and dependencies for implementing a new admin-only scraper Django app for parsing vinted.nl via Playwright.

**Key Finding**: The codebase is well-structured with comprehensive patterns already in place. Playwright is already a dependency, and the project has existing scraper functionality with similar requirements.

## 1. Current Django Project Structure

### 1.1 Project Layout
```
webapp/
├── webapp/                    # Django project configuration
│   ├── settings.py           # Main settings file
│   ├── urls.py              # Root URL configuration
│   ├── templates/           # Project-level templates
│   └── wsgi.py/asgi.py      # WSGI/ASGI configuration
├── library/                  # Main Django app
│   ├── models.py            # Core business models
│   ├── admin.py             # Django admin configuration
│   ├── views.py             # View functions
│   ├── urls.py              # App URL patterns
│   ├── forms.py             # Form definitions
│   ├── services/            # Business logic layer
│   ├── management/commands/ # Custom management commands
│   ├── populate/            # Data population and scraping
│   ├── templates/           # App-specific templates
│   └── static/              # Static assets
├── scraper/                  # Empty scraper app (already exists)
│   ├── models.py            # Currently empty
│   ├── admin.py             # Currently empty
│   └── apps.py              # Basic app configuration
└── manage.py                # Django management script
```

### 1.2 Django Settings Analysis

**File**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/webapp/settings.py`

Key configurations:
- **Django Version**: 5.1+
- **Database**: SQLite (development: `webapp/db.sqlite3`, production: `/var/opt/babylon/db.sqlite3`)
- **Authentication**: `LoginRequiredMiddleware` - **All views require authentication by default**
- **HTMX Integration**: `django_htmx` middleware for dynamic interactions
- **Logging**: Comprehensive logging configuration with console handler
- **Time Zone**: Europe/Amsterdam
- **Static Files**: Standard Django static file handling

**Authentication Pattern**: 
- Default: All views require login via `LoginRequiredMiddleware`
- Exception: Use `@login_not_required` decorator for public views
- **Perfect for admin-only scraper app requirements**

## 2. Existing Models and Database Patterns

### 2.1 Model Architecture

**File**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/library/models.py`

**Patterns Observed**:
- **Type Hints**: Comprehensive use of `typing` module and Python 3.12+ type annotations
- **Custom Managers**: Example with `RecentBookManager` for filtered querysets
- **Relationships**: OneToOne, ForeignKey with proper `related_name` attributes
- **Custom Save Methods**: Override `save()` for business logic (image processing, async tasks)
- **Property Methods**: Clean API with `@property` decorators
- **Model Methods**: Business logic encapsulated in model methods

**Key Model Examples**:
```python
class Book(models.Model):
    # Fields with proper null/blank handling
    isbn = models.CharField(max_length=20, null=True, blank=True)
    title = models.CharField(max_length=500, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    # Custom managers
    objects = models.Manager()
    recent = RecentBookManager()
    
    # Custom save with parameters
    def save(self, *args, image_link_changed=True, generate_embedding=True, **kwargs):
        # Business logic before save
        super().save(*args, **kwargs)
        # Async operations after save
```

**Recommended Model Pattern for Scraper App**:
```python
class SavedSearch(models.Model):
    search_query = models.TextField()  # Store as string as required
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    next_execution = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    
    # Custom manager for due searches
    objects = models.Manager()
    due = DueSearchManager()  # For scheduled execution
```

### 2.2 Database Indexing Patterns

Models include strategic indexing:
```python
class Meta:
    indexes = [
        models.Index(fields=["book", "-date_read"]),
        models.Index(fields=["date_read"]),
    ]
```

## 3. Admin Setup and Patterns

**File**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/library/admin.py`

**Current Pattern**:
```python
class ReviewInline(admin.TabularInline):
    model = Review

class BookAdmin(admin.ModelAdmin):
    model = Book
    inlines = [ReviewInline]

admin.site.register(Book, BookAdmin)
```

**Recommended Pattern for Scraper App**:
- Use `ModelAdmin` classes for customization
- Implement inlines for related models
- Add custom admin actions for scraping operations
- Utilize Django admin's built-in permissions (perfect for admin-only requirement)

## 4. Dependencies and Playwright Integration

**File**: `/Users/stas.kazhavets/personal-projects/babylon/pyproject.toml`

**Current Dependencies**:
```toml
dependencies = [
    "Django>=5.1",
    "requests",
    "beautifulsoup4",
    "Pillow",
    "django-htmx", 
    "openai",
    "playwright",  # ✅ Already available!
]
```

**Existing Playwright Usage**: 
**File**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/library/populate/bookfinder_scraper.py`

The codebase already has sophisticated Playwright implementation:
```python
class BookFinderScraper:
    def _do_headless_browser_request(self, url, isbn) -> t.Optional[str]:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            page.goto(url.format(isbn=isbn), wait_until="networkidle")
            
            # WAF token handling
            time.sleep(5)
            cookies = context.cookies()
            token_exists = any(c["name"] == "aws-waf-token" for c in cookies)
            
            if not token_exists:
                logger.warning("WAF token not detected")
                return None
                
            page.reload(wait_until="networkidle")
            html = page.content()
            browser.close()
            return html
```

**Recommended Vinted.nl Scraper Pattern**:
- Follow existing error handling and retry logic
- Implement similar WAF/anti-bot detection patterns
- Use BeautifulSoup for HTML parsing (already a dependency)
- Follow logging patterns with proper exception handling

## 5. Authentication and Authorization Patterns

### 5.1 Authentication Setup

**Global Authentication**: `LoginRequiredMiddleware` in settings ensures all views require authentication.

**Exception Handling**: Views can use `@login_not_required` decorator for public access.

**Admin Access**: Django admin is available at `/admin/` with built-in Django permissions.

### 5.2 URL Configuration

**File**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/webapp/urls.py`

```python
urlpatterns = [
    path("admin/", admin.site.urls),  # Django admin
    path("library/", include("library.urls", namespace="library")),
    path("accounts/", include("django.contrib.auth.urls")),  # Login/logout
]
```

**Recommendation for Scraper App**:
- No additional authentication needed - Django admin provides perfect admin-only interface
- Add scraper URLs to main urlpatterns if needed for custom views
- Use Django admin for all scraper management operations

## 6. Management Command Patterns

**Directory**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/library/management/commands/`

**Existing Commands**:
- `generate_embeddings.py`
- `generate_recommendations.py` 
- `improve_description.py`

### 6.1 Command Structure Pattern

**File**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/library/management/commands/generate_embeddings.py`

**Comprehensive Pattern**:
```python
class Command(BaseCommand):
    help = "Generate embeddings for books using OpenAI API"

    def add_arguments(self, parser):
        parser.add_argument("--book-id", type=int, help="Specific book ID")
        parser.add_argument("--force", action="store_true", help="Force regenerate")
        parser.add_argument("--batch-size", type=int, default=10, help="Batch size")
        parser.add_argument("--dry-run", action="store_true", help="Show what would be processed")

    def handle(self, *args, **options):
        # Argument extraction
        book_id = options.get("book_id")
        dry_run = options["dry_run"]
        
        # Business logic with proper error handling
        # Transaction management
        # Progress reporting
```

**Key Patterns**:
- Comprehensive argument parsing
- Dry-run mode for testing
- Batch processing capabilities
- Transaction management with `transaction.atomic()`
- Proper logging and progress reporting
- Error handling with styled output

**Recommended Scraper Command Pattern**:
```python
class Command(BaseCommand):
    help = "Execute due Vinted searches and scrape results"
    
    def add_arguments(self, parser):
        parser.add_argument("--search-id", type=int, help="Execute specific search")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--force", action="store_true")
        
    def handle(self, *args, **options):
        # Get due searches
        # Execute Playwright scraping
        # Store results in database
        # Update next execution time
```

## 7. Services Layer Architecture

**Directory**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/library/services/`

### 7.1 Service Organization

**File**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/library/services/__init__.py`

```python
from .book_events import get_book_events
from .book_search import BookSearch
from .description_improver import DescriptionImprover

__all__ = [
    "get_book_events",
    "BookSearch", 
    "DescriptionImprover",
]
```

**Patterns**:
- Clean service layer separation
- Proper `__all__` exports
- Business logic encapsulated in service classes
- Dataclasses for structured data

**Recommended Scraper Service Structure**:
```python
# services/vinted_scraper.py
class VintedScraper:
    def execute_search(self, search_query: str) -> List[VintedItem]:
        # Playwright scraping logic
        
    def parse_results(self, html: str) -> List[VintedItem]:
        # BeautifulSoup parsing logic

# services/search_scheduler.py  
class SearchScheduler:
    def get_due_searches(self) -> QuerySet[SavedSearch]:
        # Get searches ready for execution
        
    def update_next_execution(self, search: SavedSearch):
        # Update scheduling information
```

## 8. Code Conventions and Styling

### 8.1 Type Checking

**File**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/mypy.ini`

```ini
[mypy]
python_version = 3.12
plugins = mypy_django_plugin.main
strict_optional = True

[mypy.plugins.django-stubs]
django_settings_module = "webapp.settings"
```

**Project uses**:
- Comprehensive type hints throughout codebase
- MyPy for static type checking
- Django-stubs for Django-specific type checking
- Python 3.12+ features

### 8.2 Code Style Patterns

**Observed Patterns**:
- **Imports**: `from __future__ import annotations` for forward references
- **Type Hints**: `import typing as t` and proper generic usage
- **Logging**: Logger per module with `logger = logging.getLogger(__name__)`
- **Constants**: ALL_CAPS with clear naming
- **Docstrings**: Present in service classes
- **Error Handling**: Comprehensive exception handling with proper logging

**Example Code Style**:
```python
from __future__ import annotations
import typing as t
import logging

from django.db import models
from django.core.validators import MinValueValidator

logger = logging.getLogger(__name__)

class MyModel(models.Model):
    field: models.CharField = models.CharField(max_length=100)
    
    def my_method(self) -> t.Optional[str]:
        """Clear docstring describing method purpose."""
        try:
            # Implementation
            return result
        except Exception as e:
            logger.exception("Error in my_method", exc_info=True)
            return None
```

## 9. Forms and UI Patterns

**File**: `/Users/stas.kazhavets/personal-projects/babylon/webapp/library/forms.py`

**Pattern Analysis**:
```python
class BookForm(forms.Form):
    # Organized field sections
    section_id_fields = {"isbn", "goodreads_id"}
    section_optional_fields = {"title", "description", "author"}
    
    # Custom widgets with Bootstrap styling
    isbn = forms.CharField(
        widget=forms.TextInput(attrs={"class": "form-control form-control-sm"})
    )
    
    def clean_isbn(self):
        # Custom validation logic
```

**UI Framework**: Bootstrap CSS with custom styling

## 10. Recommendations for Scraper App Implementation

### 10.1 App Structure

1. **Activate Existing Scraper App**:
   - Add `"scraper.apps.ScraperConfig"` to `INSTALLED_APPS`
   - The basic app structure already exists

2. **Models** (`scraper/models.py`):
```python
from __future__ import annotations
import typing as t
from django.db import models
from django.utils import timezone
from datetime import timedelta

class SavedSearchManager(models.Manager):
    def due(self):
        return self.filter(
            is_active=True,
            next_execution__lte=timezone.now()
        )

class SavedSearch(models.Model):
    search_query = models.TextField(help_text="Vinted search query as string")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    next_execution = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    execution_interval = models.DurationField(default=timedelta(hours=24))
    
    objects = models.Manager()
    due = SavedSearchManager()
    
    class Meta:
        indexes = [
            models.Index(fields=["is_active", "next_execution"]),
        ]

class VintedItem(models.Model):
    search = models.ForeignKey(SavedSearch, on_delete=models.CASCADE)
    vinted_id = models.CharField(max_length=100, unique=True)
    title = models.CharField(max_length=500)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    url = models.URLField()
    image_url = models.URLField(null=True, blank=True)
    scraped_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        indexes = [
            models.Index(fields=["search", "-scraped_at"]),
            models.Index(fields=["vinted_id"]),
        ]
```

3. **Admin** (`scraper/admin.py`):
```python
from django.contrib import admin
from .models import SavedSearch, VintedItem

class VintedItemInline(admin.TabularInline):
    model = VintedItem
    readonly_fields = ("scraped_at",)
    extra = 0

@admin.register(SavedSearch)
class SavedSearchAdmin(admin.ModelAdmin):
    list_display = ("search_query", "is_active", "next_execution", "created_at")
    list_filter = ("is_active", "created_at")
    readonly_fields = ("created_at", "updated_at")
    inlines = [VintedItemInline]
    
    actions = ["execute_searches"]
    
    def execute_searches(self, request, queryset):
        # Custom admin action to trigger scraping
        pass

@admin.register(VintedItem) 
class VintedItemAdmin(admin.ModelAdmin):
    list_display = ("title", "price", "search", "scraped_at")
    list_filter = ("search", "scraped_at")
    readonly_fields = ("scraped_at",)
```

4. **Services** (`scraper/services/`):

**vinted_scraper.py**:
```python
from __future__ import annotations
import typing as t
import logging
from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

class VintedScraper:
    def execute_search(self, search_query: str) -> t.Optional[str]:
        """Execute search on vinted.nl using Playwright."""
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context()
            page = context.new_page()
            
            try:
                # Navigate to Vinted search
                search_url = f"https://www.vinted.nl/catalog?search_text={search_query}"
                page.goto(search_url, wait_until="networkidle")
                
                # Handle any anti-bot measures similar to bookfinder_scraper.py
                html = page.content()
                return html
                
            except Exception as e:
                logger.exception(f"Error scraping Vinted for query: {search_query}")
                return None
            finally:
                browser.close()
    
    def parse_results(self, html: str) -> t.List[dict]:
        """Parse Vinted HTML results."""
        soup = BeautifulSoup(html, "html.parser")
        # Implement Vinted-specific parsing logic
        results = []
        return results
```

5. **Management Command** (`scraper/management/commands/execute_due_searches.py`):
```python
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from scraper.models import SavedSearch
from scraper.services.vinted_scraper import VintedScraper

class Command(BaseCommand):
    help = "Execute due Vinted searches and store results"
    
    def add_arguments(self, parser):
        parser.add_argument("--search-id", type=int, help="Execute specific search")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--force", action="store_true")
    
    def handle(self, *args, **options):
        scraper = VintedScraper()
        
        if options.get("search_id"):
            searches = SavedSearch.objects.filter(id=options["search_id"])
        elif options["force"]:
            searches = SavedSearch.objects.filter(is_active=True)
        else:
            searches = SavedSearch.due.all()
            
        self.stdout.write(f"Found {searches.count()} searches to execute")
        
        for search in searches:
            if options["dry_run"]:
                self.stdout.write(f"DRY RUN: Would execute {search.search_query}")
                continue
                
            self.stdout.write(f"Executing search: {search.search_query}")
            
            with transaction.atomic():
                # Execute scraping
                # Store results
                # Update next_execution
                search.next_execution = timezone.now() + search.execution_interval
                search.save()
```

### 10.2 Integration Steps

1. **Update Settings**:
   - Add `"scraper.apps.ScraperConfig"` to `INSTALLED_APPS`

2. **Database Migration**:
   ```bash
   cd webapp && uv run python manage.py makemigrations scraper
   cd webapp && uv run python manage.py migrate
   ```

3. **Admin Access**:
   - Access Django admin at `/admin/`
   - Manage SavedSearch entries
   - Monitor VintedItem results

4. **Scheduling**:
   - Use management command with cron for scheduled execution
   - Or integrate with Django-Q/Celery for background processing

### 10.3 Authentication Security

Since `LoginRequiredMiddleware` is enabled globally:
- Django admin is automatically protected
- All custom views will require authentication
- No additional authentication setup needed
- Perfect for admin-only requirement

## 11. Testing and Quality Assurance

**Development Dependencies**:
- `mypy` for type checking
- `django-stubs` for Django type checking
- `bpython` for enhanced REPL

**Recommended Testing Approach**:
```bash
# Type checking
cd webapp && uv run mypy . --config-file=mypy.ini

# Django checks
cd webapp && uv run python manage.py check

# Dry-run testing
cd webapp && uv run python manage.py execute_due_searches --dry-run
```

## 12. Deployment Considerations

**Current Setup**:
- **Development**: SQLite at `webapp/db.sqlite3` with `DJANGO_DEVELOPMENT=1`
- **Production**: SQLite at `/var/opt/babylon/db.sqlite3`
- **Docker**: Dockerfile available for containerized deployment

**Scraper-Specific Considerations**:
- Playwright requires additional system dependencies in Docker
- May need to handle rate limiting and anti-bot measures
- Consider proxy rotation similar to existing `proxies.py` in library app

## Conclusion

The existing Django codebase provides excellent patterns and infrastructure for implementing the Vinted scraper app. Key advantages:

1. ✅ **Playwright already integrated** with sophisticated anti-bot handling
2. ✅ **Perfect authentication setup** with `LoginRequiredMiddleware`
3. ✅ **Comprehensive patterns** for models, admin, services, and management commands
4. ✅ **Type safety** with MyPy and django-stubs
5. ✅ **Clean architecture** with services layer separation

The scraper app can be implemented following existing patterns with minimal additional dependencies or architectural changes. The empty `scraper/` app directory provides a perfect starting point that follows Django conventions.