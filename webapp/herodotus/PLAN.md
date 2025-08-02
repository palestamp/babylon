# Historical Timeline Application - Complete Implementation Plan

## Project Overview
Create a Django-based historical timeline application in the `webapp/herodotus/` folder that allows users to map and explore historical events on an interactive, zoomable timeline.

## Backend Implementation (Django + DRF)

### 1. Django Models (`herodotus/models.py`)
```python
class Event(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    start_timestamp = models.DateTimeField()
    end_timestamp = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
```

### 2. Django REST Framework API (`herodotus/serializers.py`, `herodotus/views.py`)
- Event CRUD endpoints using DRF ViewSets
- Pagination for efficient loading
- Date range filtering for viewport queries
- Input validation for date formats (YYYY-MM-DD and YYYY-MM-DD HH:MM)

### 3. Database Migration
- Create initial migration for Event model
- SQLite database integration following project conventions

## Frontend Implementation (TypeScript SPA)

### 1. Technology Stack
- **TypeScript** for type safety and rich interactions
- **HTML/CSS with absolute positioning** for timeline rendering
- **Modern build tools** (Vite/Webpack)
- **Fetch API** for Django REST API communication

### 2. Core Components

#### Timeline Container
- Horizontal timeline (left-to-right time flow)
- Zoom controls with arbitrary zoom levels
- Pan/scroll functionality
- Viewport management with smart DOM culling

#### Event Rendering
- HTML elements with absolute positioning
- Automatic stacking to prevent overlaps
- Event representation: full form when space allows, dots when too small
- Drag-to-adjust time spans
- Double-click for edit modal

#### Time Grid System
- Dynamic markers and grid lines
- Adaptive scaling (years → months → days based on zoom)
- Clear time labels

#### User Interface
- "Add Event" button → modal with title, description, start/end timestamps
- Edit modal (same fields as creation)
- Delete functionality

### 3. Smart DOM Management
- Render only events in viewport + buffer zone
- Dynamically create/destroy DOM nodes as users pan/zoom
- Efficient coordinate calculations for positioning

## Implementation Steps

### Phase 1: Backend Foundation
1. Create Event model and migrations
2. Set up DRF serializers and viewsets
3. Implement CRUD API endpoints
4. Add date range filtering and pagination

### Phase 2: Frontend Core
1. Set up TypeScript build environment
2. Create timeline container with zoom/pan
3. Implement basic event rendering with absolute positioning
4. Add time grid and markers system

### Phase 3: Interactions
1. Implement "Add Event" modal and form submission
2. Add drag-to-adjust functionality for events
3. Implement double-click edit modal
4. Add delete functionality

### Phase 4: Optimization
1. Implement smart DOM culling/viewport management
2. Add event stacking algorithm to prevent overlaps
3. Optimize rendering performance
4. Add proper error handling and loading states

### Phase 5: Polish
1. Responsive design and mobile considerations
2. Keyboard shortcuts and accessibility
3. Visual improvements and animations
4. Testing and debugging

## Future Enhancements (Post-MVP)
- Historical date support (BCE/CE, circa dates)
- Event categories and filtering
- Export/import functionality
- Collaborative editing
- Event linking and relationships

This plan provides a solid foundation for a historical timeline application with room for future growth while maintaining focus on the core MVP functionality.