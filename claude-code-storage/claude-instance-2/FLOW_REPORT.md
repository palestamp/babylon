# Django Scraper App Flow Analysis Report

## Executive Summary

This report provides a comprehensive analysis of code flow and execution paths for implementing a Django scraper app that parses vinted.nl via Playwright. The analysis covers all data flows, execution paths, and integration points based on the existing Django codebase patterns.

**Architecture Overview**: Admin-only Django app with scheduled scraping, database storage, and comprehensive error handling following established codebase patterns.

## 1. Data Flow Analysis: SavedSearch Creation to Execution

### 1.1 SavedSearch Creation Flow

```
Admin User Authentication → Django Admin Interface → Form Validation → Database Storage
```

**Detailed Flow:**
1. **Authentication Gate**: User accesses `/admin/` (protected by `LoginRequiredMiddleware`)
2. **Admin Interface**: Navigate to `/admin/scraper/savedsearch/add/`
3. **Form Processing**: 
   - `SavedSearchAdmin` form with validation
   - Required fields: `search_query` (TextField), `next_execution` (DateTimeField)
   - Optional fields: `execution_interval` (default 24 hours), `is_active` (default True)
4. **Model Save**: 
   - Form validation → `SavedSearch.save()` method
   - Database insert with timestamp fields auto-populated
   - Index creation on `[is_active, next_execution]` for efficient querying

**Database Schema:**
```python
SavedSearch:
  - search_query: TextField (stores Vinted search as string)
  - created_at: DateTimeField (auto_now_add=True)
  - updated_at: DateTimeField (auto_now=True) 
  - next_execution: DateTimeField (scheduling field)
  - is_active: BooleanField (default=True)
  - execution_interval: DurationField (default=timedelta(hours=24))
```

### 1.2 Scheduled Execution Query Flow

```
Management Command → Custom Manager → Database Query → Due Search Selection
```

**Query Path:**
1. **Command Trigger**: `python manage.py execute_due_searches`
2. **Manager Method**: `SavedSearch.due.all()` custom manager
3. **SQL Query**: 
   ```sql
   SELECT * FROM scraper_savedsearch 
   WHERE is_active = TRUE AND next_execution <= NOW()
   ORDER BY next_execution
   ```
4. **Result Set**: QuerySet of SavedSearch instances ready for execution

## 2. Scraping Execution Flow Using Playwright

### 2.1 Management Command Orchestration

```
Command Args Parsing → Search Selection → Batch Processing → Individual Execution
```

**Command Flow:**
```python
# Command argument processing
search_id = options.get("search_id")      # Execute specific search
dry_run = options["dry_run"]              # Test mode without execution
force = options["force"]                  # Ignore scheduling, execute all active

# Search selection logic
if search_id:
    searches = SavedSearch.objects.filter(id=search_id)
elif force:
    searches = SavedSearch.objects.filter(is_active=True)  
else:
    searches = SavedSearch.due.all()  # Scheduled searches only
```

### 2.2 VintedScraper Service Execution

```
Search Query → Playwright Launch → Page Navigation → Content Extraction → Browser Cleanup
```

**Playwright Execution Path:**
1. **Browser Initialization**:
   ```python
   with sync_playwright() as pw:
       browser = pw.chromium.launch(headless=True)
       context = browser.new_context()
       page = context.new_page()
   ```

2. **Navigation Flow**:
   ```python
   search_url = f"https://www.vinted.nl/catalog?search_text={search_query}"
   page.goto(search_url, wait_until="networkidle")
   ```

3. **Anti-Bot Handling** (following existing BookFinderScraper pattern):
   - Wait for page stabilization (`time.sleep(5)`)
   - Check for anti-bot tokens in cookies
   - Reload page if necessary
   - Implement retry logic with exponential backoff

4. **Content Extraction**:
   ```python
   html = page.content()
   browser.close()
   return html
   ```

### 2.3 HTML Parsing and Data Extraction

```
Raw HTML → BeautifulSoup Parsing → Item Data Extraction → Structured Data Return
```

**Parsing Flow:**
1. **BeautifulSoup Initialization**: `soup = BeautifulSoup(html, "html.parser")`
2. **Item Container Selection**: Find Vinted item containers using CSS selectors
3. **Data Extraction Loop**:
   ```python
   for item_element in item_containers:
       item_data = {
           'vinted_id': extract_vinted_id(item_element),
           'title': extract_title(item_element),
           'price': extract_price(item_element),
           'url': extract_url(item_element),
           'image_url': extract_image_url(item_element)
       }
       results.append(item_data)
   ```

## 3. Database Storage and Retrieval Patterns

### 3.1 Transaction Management Flow

```
Data Validation → Transaction Start → Bulk Insert → Constraint Checking → Commit/Rollback
```

**Storage Pattern:**
```python
with transaction.atomic():
    for item_data in scraped_results:
        vinted_item, created = VintedItem.objects.get_or_create(
            vinted_id=item_data['vinted_id'],
            defaults={
                'search': saved_search,
                'title': item_data['title'],
                'price': item_data['price'],
                'url': item_data['url'],
                'image_url': item_data['image_url']
            }
        )
    
    # Update search execution time
    saved_search.next_execution = timezone.now() + saved_search.execution_interval
    saved_search.save()
```

### 3.2 Data Relationship Flow

```
SavedSearch (1) → VintedItem (Many) via ForeignKey
```

**Model Relationships:**
```python
class VintedItem(models.Model):
    search = models.ForeignKey(SavedSearch, on_delete=models.CASCADE, related_name='items')
    vinted_id = models.CharField(max_length=100, unique=True)  # Duplicate prevention
    # ... other fields
```

**Index Strategy:**
- `SavedSearch`: `[is_active, next_execution]` for scheduling queries
- `VintedItem`: `[search, -scraped_at]` for chronological item access
- `VintedItem`: `[vinted_id]` for duplicate prevention

## 4. Admin Interface Interaction Flows

### 4.1 Authentication and Authorization Flow

```
User Request → LoginRequiredMiddleware → Django Auth → Admin Permission Check → View Access
```

**Security Layer:**
- **Global Protection**: `LoginRequiredMiddleware` in settings.py protects all views
- **Admin Access**: Django admin built-in permissions system
- **No Additional Auth Needed**: Perfect for admin-only requirement

### 4.2 Admin CRUD Operations Flow

**Create Flow:**
```
Admin Interface → SavedSearchAdmin Form → Validation → Model.save() → Database Insert → Admin Success Response
```

**Read Flow:**
```
Admin List View → Database Query → Filtering/Searching → Pagination → Template Rendering
```

**Update Flow:**
```
Change Form → Field Validation → Model Update → Related Items Update → Database Commit
```

**Delete Flow:**
```
Delete Confirmation → Cascade to VintedItems → Database Transaction → Success Redirect
```

### 4.3 Admin Inline Integration

```
SavedSearch Detail View → VintedItemInline → Related Items Display → Readonly Fields → Action Buttons
```

**Inline Configuration:**
```python
class VintedItemInline(admin.TabularInline):
    model = VintedItem
    readonly_fields = ("scraped_at", "vinted_id", "title", "price")
    extra = 0
    can_delete = False
```

## 5. Scheduling and Management Command Execution Flow

### 5.1 Command Discovery and Execution

```
Django Management System → Command Registration → Argument Parsing → Business Logic → Output Formatting
```

**Command Structure:**
```python
class Command(BaseCommand):
    help = "Execute due Vinted searches and store results"
    
    def add_arguments(self, parser):
        # Argument definitions following existing patterns
        
    def handle(self, *args, **options):
        # Main execution logic
```

### 5.2 Batch Processing Flow

```
Search Collection → Progress Tracking → Individual Processing → Error Handling → Summary Report
```

**Processing Pattern:**
```python
total_searches = searches.count()
processed = 0
errors = 0

for search in searches:
    try:
        if options["dry_run"]:
            self.stdout.write(f"DRY RUN: Would execute {search.search_query}")
            continue
            
        # Execute scraping logic
        scraper = VintedScraper()
        html = scraper.execute_search(search.search_query)
        
        if html:
            results = scraper.parse_results(html)
            # Store results with transaction
            processed += 1
        else:
            errors += 1
            
    except Exception as e:
        logger.exception(f"Error processing search {search.id}")
        errors += 1

# Summary reporting
self.stdout.write(f"Processed: {processed}, Errors: {errors}")
```

### 5.3 Scheduling Update Flow

```
Successful Execution → Next Execution Calculation → Database Update → Scheduling Queue Update
```

**Update Logic:**
```python
# After successful scraping
search.next_execution = timezone.now() + search.execution_interval
search.updated_at = timezone.now()  # Auto-updated by model
search.save()
```

## 6. Error Handling and Logging Flows

### 6.1 Multi-Layer Error Handling

```
Application Layer → Service Layer → Playwright Layer → Database Layer → Logging Layer
```

**Error Handling Hierarchy:**

1. **Playwright Level**:
   ```python
   try:
       page.goto(search_url, wait_until="networkidle")
       html = page.content()
   except PlaywrightTimeoutError:
       logger.warning(f"Timeout for search: {search_query}")
       return None
   except Exception as e:
       logger.exception(f"Playwright error for search: {search_query}")
       return None
   finally:
       browser.close()
   ```

2. **Service Level**:
   ```python
   try:
       results = scraper.parse_results(html)
   except (AttributeError, ValueError) as e:
       logger.error(f"Parsing error for search {search.id}: {e}")
       results = []
   ```

3. **Database Level**:
   ```python
   try:
       with transaction.atomic():
           # Database operations
   except IntegrityError as e:
       logger.warning(f"Duplicate item detected: {e}")
   except DatabaseError as e:
       logger.error(f"Database error: {e}")
       # Retry logic or graceful degradation
   ```

### 6.2 Logging Flow Architecture

```
Application Events → Module Logger → Root Logger → Handler → Output Destination
```

**Logging Configuration:**
```python
# Module-level logger (following codebase pattern)
logger = logging.getLogger(__name__)

# Structured logging with context
logger.info("Starting scraper execution", extra={
    'search_id': search.id,
    'search_query': search.search_query,
    'execution_time': timezone.now().isoformat()
})

# Error logging with full context
logger.exception("Scraping failed", extra={
    'search_id': search.id,
    'error_type': type(e).__name__,
    'url': search_url
}, exc_info=True)
```

### 6.3 Retry and Recovery Flow

```
Initial Failure → Error Classification → Retry Decision → Backoff Calculation → Retry Attempt → Success/Final Failure
```

**Retry Logic Pattern:**
```python
max_retries = 3
retry_delay = 1  # seconds

for attempt in range(max_retries):
    try:
        html = scraper.execute_search(search_query)
        if html:
            break
    except Exception as e:
        if attempt == max_retries - 1:
            logger.error(f"Final failure after {max_retries} attempts")
            raise
        
        delay = retry_delay * (2 ** attempt)  # Exponential backoff
        logger.warning(f"Retry {attempt + 1}/{max_retries} in {delay}s")
        time.sleep(delay)
```

## 7. Integration Points with Existing Django App

### 7.1 Settings Integration Flow

```
Django Startup → Settings Loading → App Registration → Middleware Loading → URL Configuration
```

**Integration Steps:**
1. **App Registration**: Add `"scraper.apps.ScraperConfig"` to `INSTALLED_APPS`
2. **Middleware Reuse**: Leverage existing `LoginRequiredMiddleware`
3. **Database Sharing**: Use same SQLite configuration
4. **Logging Integration**: Use existing logging configuration

### 7.2 Database Migration Flow

```
Model Changes → Migration Generation → Migration Execution → Schema Updates → Index Creation
```

**Migration Process:**
```bash
# Generate migrations
cd webapp && uv run python manage.py makemigrations scraper

# Apply migrations  
cd webapp && uv run python manage.py migrate

# Verify schema
cd webapp && uv run python manage.py sqlmigrate scraper 0001
```

### 7.3 Service Layer Integration

```
Scraper Services → Shared Utilities → Library Services → Cross-App Communication
```

**Service Integration Pattern:**
```python
# scraper/services/__init__.py
from .vinted_scraper import VintedScraper
from .search_scheduler import SearchScheduler

__all__ = [
    "VintedScraper",
    "SearchScheduler",
]

# Potential integration with library services
from library.services import BookSearch  # For enhanced functionality
```

### 7.4 Admin Interface Integration

```
Django Admin Discovery → Model Registration → Admin Site Integration → Permission Inheritance
```

**Admin Integration:**
- Automatic model discovery in Django admin
- Inherits existing admin styling and permissions
- Uses same authentication system
- Integrates with existing admin customizations

### 7.5 URL and Routing Integration

```
Root URLs → App URL Inclusion → Namespace Resolution → View Routing → Template Resolution
```

**Current URL Structure:**
```python
# webapp/urls.py
urlpatterns = [
    path("admin/", admin.site.urls),  # Scraper models appear here automatically
    path("library/", include("library.urls", namespace="library")),
    # Optional: path("scraper/", include("scraper.urls", namespace="scraper")),
]
```

## 8. Performance and Optimization Flows

### 8.1 Database Query Optimization

```
Query Planning → Index Usage → Result Caching → Connection Pooling → Query Analysis
```

**Optimization Strategies:**
- Strategic indexing on frequently queried fields
- QuerySet optimization with `select_related()` and `prefetch_related()`
- Bulk operations for large datasets
- Database connection reuse

### 8.2 Scraping Performance Flow

```
Request Queuing → Browser Pool Management → Rate Limiting → Resource Cleanup → Performance Monitoring
```

**Performance Considerations:**
- Browser instance reuse where possible
- Rate limiting to avoid being blocked
- Memory management with proper browser cleanup
- Concurrent execution for multiple searches (future enhancement)

## 9. Deployment and Production Flows

### 9.1 Production Deployment Flow

```
Code Deploy → Migration Execution → Static Files Collection → Service Restart → Health Check
```

**Deployment Process:**
1. **Code Deployment**: Update codebase with scraper app
2. **Database Migration**: Run migrations for new models
3. **Dependency Update**: Ensure Playwright browsers are installed
4. **Service Configuration**: Update systemd/supervisor configs for management commands
5. **Cron Setup**: Configure scheduled execution

### 9.2 Monitoring and Maintenance Flow

```
Health Checks → Performance Monitoring → Error Alerting → Log Analysis → Maintenance Tasks
```

**Monitoring Points:**
- Scraping success/failure rates
- Database growth and performance
- Browser resource usage
- Error frequency and types

## 10. Security and Compliance Flows

### 10.1 Security Flow

```
Authentication → Authorization → Input Validation → Output Sanitization → Audit Logging
```

**Security Measures:**
- Django admin authentication and permissions
- Input validation for search queries
- SQL injection prevention via Django ORM
- XSS prevention in admin templates
- Rate limiting for scraping operations

### 10.2 Compliance and Ethics Flow

```
Terms of Service Review → Rate Limiting → Respectful Scraping → Data Retention → Privacy Protection
```

**Ethical Considerations:**
- Respect robots.txt and rate limits
- Implement delays between requests
- Monitor for anti-bot measures
- Data retention policies
- User privacy protection

## Conclusion

The scraper Django app integration follows established patterns in the existing codebase, providing:

1. **Comprehensive Data Flow**: From SavedSearch creation through execution to result storage
2. **Robust Error Handling**: Multi-layer error handling with retry logic and logging
3. **Seamless Integration**: Leverages existing authentication, database, and service patterns
4. **Production Ready**: Includes monitoring, performance optimization, and deployment considerations
5. **Security First**: Built-in authentication and permission controls
6. **Maintainable Architecture**: Follows Django best practices and existing code conventions

The implementation can leverage all existing infrastructure while adding minimal complexity to the codebase.