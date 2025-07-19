# Reading Review Functionality Requirements

## Document Information
- **Feature**: Reading Review System
- **Date**: 2025-07-19
- **Status**: Implemented
- **Priority**: Medium

## Overview
Transform the current single read_date field in the Book model to support multiple reading sessions with reviews, ratings, and multiple read dates for each book.

## EARS Requirements

### REQ-001: Review Model Creation
**The system shall** create a new Review model **when** a user needs to track multiple reading sessions for a book **so that** each reading instance can be recorded with its own date, rating, and review content.

**Acceptance Criteria:**
- Review model includes book (ForeignKey), date_read (DateField), rating (IntegerField 1-5), and review (TextField, optional)
- One-to-many relationship: Book → Reviews
- Review model includes created_at and updated_at timestamps

### REQ-002: Data Migration
**The system shall** migrate existing read_date data from Book model to Review model **when** the database is migrated **so that** no existing reading data is lost.

**Acceptance Criteria:**
- All books with existing read_date create corresponding Review records
- Original read_date data is preserved in new Review records
- Migration is reversible for rollback scenarios
- No data loss during migration process

### REQ-003: Book Model Cleanup
**The system shall** remove the read_date field from Book model **when** Review model is implemented **so that** reading data is centralized in the Review model.

**Acceptance Criteria:**
- read_date field removed from Book model
- RecentBookManager updated to use Review model
- All model references to read_date updated

### REQ-004: Creating Review
**The system shall** add new Review to the book **when** users open Add Review page from book details page **so that** reading sessions can be added on a different page.

**Acceptance Criteria:**
- Remove read_date from BookForm
- Add Review button on to book Details page
- Add separate page for review creation/edition.
- Support adding multiple reviews per book
- Allow editing/deleting existing reviews

### REQ-005: Search Functionality Updates
**The system shall** update BookSearch to use Review model **when** filtering by read status **so that** search functionality continues to work with the new data structure.

**Acceptance Criteria:**
- #read filter works with Review model (book has any reviews)
- #by:read sorting uses latest review date
- Search performance maintained or improved
- Backwards compatibility with existing search syntax

### REQ-006: Event System Updates
**The system shall** update BookEvent system to use Review model **when** tracking reading events **so that** event tracking reflects the new data structure.

**Acceptance Criteria:**
- BookReadEvent uses Review model data
- Multiple read events supported per book
- Event ordering by review date
- get_book_events function updated

### REQ-007: Query Optimization
**The system shall** implement prefetch_related for Reviews **when** querying books **so that** N+1 query problems are avoided.

**Acceptance Criteria:**
- Book queries include prefetch_related('reviews')
- Search functionality optimized for Review lookups
- No performance regression in book listing
- Database query count minimized

### REQ-008: Template Updates
**The system shall** update book view templates to display Review data **when** showing book details **so that** users can see reading history, ratings, and reviews.

**Acceptance Criteria:**
- Book detail page shows all reviews chronologically
- Each review displays date, rating (1-5 stars), and review text
- Latest review date shown in book cards
- Read status based on Review existence

### REQ-009: Graph Compatibility
**The system shall** maintain graph functionality using Review data **when** generating reading statistics **so that** visualizations continue to work with book reading status.

**Acceptance Criteria:**
- Graphs use Review.date_read for read books
- Multiple readings count as single "read" status for statistics
- Existing graph functionality preserved
- No breaking changes to data visualization

### REQ-010: Rating System
**The system shall** implement rating functionality **when** users create reviews **so that** book quality can be tracked alongside reading dates.

**Acceptance Criteria:**
- Rating field accepts integers 1-5
- Rating is optional (can be null)
- Average rating calculation available for books
- Rating display in book views

## Proposed Review Model Design

```python
class Review(models.Model):
    book = models.ForeignKey(
        Book, 
        on_delete=models.CASCADE, 
        related_name='reviews'
    )
    date_read = models.DateField()
    rating = models.PositiveSmallIntegerField(
        null=True, 
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    review = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date_read']
        indexes = [
            models.Index(fields=['book', '-date_read']),
            models.Index(fields=['date_read']),
        ]

    def __str__(self):
        return f"{self.book.title} - {self.date_read}"
```

## Database Migration Strategy

### Phase 1: Add Review Model
1. Create Review model with migration
2. Do not remove read_date from Book yet
3. Deploy and test new model

### Phase 2: Data Migration
1. Create data migration to copy read_date to Review model
2. For each Book with read_date: create Review(book=book, date_read=book.read_date)
3. Validate all data copied correctly

### Phase 3: Update Application Code
1. Update all queries to use Review model
2. Update forms, views, services
3. Add prefetch_related for performance
4. Test thoroughly

### Phase 4: Remove Book.read_date
1. Create migration to remove read_date field from Book
2. Deploy final changes

## Technical Constraints

### TC-001: Database Performance
**The system shall** maintain or improve query performance **when** implementing Review model **so that** page load times do not increase.

### TC-002: Backwards Compatibility
**The system shall** preserve existing functionality **when** migrating to Review model **so that** current workflows continue to work.

### TC-003: Data Integrity
**The system shall** ensure referential integrity **when** implementing Review model **so that** orphaned data cannot exist.

## Out of Scope

- Book recommendation system based on ratings
- Social features (sharing reviews)
- Review moderation or approval workflow
- Integration with external review platforms
- Bulk review import functionality

## Dependencies

- Django migration system
- Existing Book model structure
- HTMX frontend framework
- Current search infrastructure
- Graph visualization system

## Code Locations Requiring Updates

### Models (library/models.py)
- **Line 52**: Remove `read_date = models.DateField(null=True)` from Book model
- **Lines 24-32**: Update RecentBookManager to use Review model instead of read_date
- **Add**: New Review model with ForeignKey to Book

### Forms (library/forms.py)
- **Line 32**: Remove "read_date" from section_optional_fields
- **Lines 151-158**: Remove read_date DateField from BookForm
- **Add**: Review form for managing reading sessions

### Services (library/services/book_search.py)
- **Line 230**: Update field mapping `"#by:read": "read_date"` to use Review model
- **Line 241**: Update `Q(read_date__isnull=False)` to check for Review existence
- **Line 281**: Update `Q(read_date__isnull=False)` for #read filter
- **Add**: Prefetch related for Review model in search queries

### Services (library/services/book_events.py)
- **Lines 46-53**: Update BookReadEvent to use Review model
- **Lines 80-88**: Update get_book_events to iterate over book.reviews.all()
- **Add**: Support for multiple read events per book

### Views (library/views.py)
- **Search and add**: All views that display or filter by read status
- **Add**: Prefetch related for reviews in book queries
- **Add**: Review management views (create, edit, delete)

### Templates
- **Search for**: All templates that display read_date or read status
- **book detail templates**: Update to show all reviews with ratings
- **book list templates**: Update to show latest review date
- **Add**: Review form templates

### Tests (library/tests.py)
- **Lines 181, 254-255**: Update sort field tests for read_date
- **Lines 263, 294, 305, 316, 325**: Update Q object tests for read filtering
- **Lines 384, 387, 407, 420, 456**: Update search query tests
- **Add**: Tests for Review model and related functionality

### Migrations
- **Add**: Migration to create Review model
- **Add**: Data migration from Book.read_date to Review
- **Add**: Migration to remove read_date from Book

### Database Queries Requiring Optimization
- **Book list views**: Add `.prefetch_related('reviews')` 
- **Search functionality**: Optimize Review lookups
- **Graph/stats views**: Update to use Review model for read status

## Risk Assessment

### High Risk
- Data migration complexity with existing read_date data
- Query performance impact with new model relationships

### Medium Risk
- Template updates requiring extensive testing
- Search functionality regression

### Low Risk
- Form updates
- Event system modifications

## Success Criteria

1. All existing books with read_date successfully migrated to Review model
2. Multiple reviews can be added per book
3. Search functionality works identically to current behavior
4. No performance regression in book listing/search
5. All existing graphs and statistics continue to work
6. Zero data loss during migration