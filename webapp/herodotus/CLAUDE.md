# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Herodotus is a Django-based historical timeline application within the larger Babylon project. It provides an interactive, zoomable timeline for mapping and exploring historical events. The application combines a Django REST API backend with a TypeScript frontend featuring modern build tooling and responsive design.

## Development Commands

IMPORTANT: All Django commands must be run from the `PROJECT_ROOT/webapp` directory.

### Environment Setup
```bash
# Install Python dependencies (from webapp/ directory)
uv sync

# Install TypeScript dependencies (from webapp/herodotus/ directory)
npm install
```

### Frontend Development (TypeScript)
```bash
# Build TypeScript for production (from webapp/herodotus/ directory)
npm run build

# Development mode with hot reload (from webapp/herodotus/ directory)
npm run dev

# Type checking without compilation (from webapp/herodotus/ directory)
npm run type-check
```

### Django Development
```bash
# Run development server (from webapp/ directory)
DJANGO_DEVELOPMENT=1 uv run python manage.py runserver

# Run migrations (from webapp/ directory)
DJANGO_DEVELOPMENT=1 uv run python manage.py makemigrations herodotus
DJANGO_DEVELOPMENT=1 uv run python manage.py migrate

# Run tests (from webapp/ directory)
DJANGO_DEVELOPMENT=1 uv run python manage.py test herodotus

# Type checking (from webapp/ directory)
uv run mypy . --config-file=mypy.ini
```

## Architecture and Code Structure

### Herodotus App Structure
- **webapp/herodotus/**: Complete Django app for timeline functionality
  - **models.py**: Event model with temporal validation
  - **serializers.py**: Django REST Framework serializers
  - **views.py**: API ViewSet and timeline view
  - **urls.py**: URL routing for both API and frontend
  - **src/**: TypeScript source code
    - **main.ts**: Application entry point and initialization
    - **timeline-container.ts**: Main timeline component with zoom/pan
    - **event-renderer.ts**: Event rendering and DOM management
    - **time-grid.ts**: Adaptive time grid system
    - **api-client.ts**: Django REST API integration
    - **types.ts**: TypeScript type definitions
  - **static/herodotus/**: Compiled assets and CSS
  - **templates/herodotus/**: Django templates

### Key Models

**Event Model (herodotus/models.py):**
- Core temporal model with title, description, start/end timestamps
- Built-in validation ensuring start_timestamp < end_timestamp
- Ordered by start_timestamp for efficient timeline rendering

### Frontend Technology Stack
- **TypeScript**: Full type safety with strict configuration
- **Vite**: Modern build system with hot reload and Django integration
- **Vanilla TypeScript**: No framework dependencies for optimal performance
- **Django Integration**: CSRF tokens, authentication, and seamless API communication

### API Architecture
- **REST API**: Complete CRUD operations via Django REST Framework
- **ViewSet**: EventViewSet with authentication, filtering, and pagination
- **Date Range Filtering**: Efficient viewport queries with start_date/end_date parameters
- **Ordering**: Supports ordering by start_timestamp, end_timestamp, created_at

## Timeline Features

### Interactive Navigation
- **Zoom Controls**: Mouse wheel zoom with adaptive zoom levels
- **Pan Navigation**: Click and drag or arrow keys for navigation
- **Responsive Grid**: Dynamic time grid (years → months → days → hours)
- **Viewport Culling**: Only renders events visible in current viewport

### Event Management
- **Event Creation**: Modal dialog with title, description, and timestamp inputs
- **Event Editing**: Double-click events to open edit modal
- **Event Details**: Click events to view detailed information
- **Smart Positioning**: Automatic event stacking to prevent overlaps

### Performance Optimizations
- **Efficient DOM Management**: Dynamic creation/destruction based on viewport
- **Debounced API Calls**: Optimized network requests during pan/zoom operations
- **Absolute Positioning**: HTML elements positioned for optimal performance

## Development Workflow

### Building and Testing
```bash
# Complete development setup
cd webapp/herodotus && npm install && npm run build
cd ../.. && DJANGO_DEVELOPMENT=1 uv run python manage.py migrate
DJANGO_DEVELOPMENT=1 uv run python manage.py runserver

# Run comprehensive test suite (23 tests)
DJANGO_DEVELOPMENT=1 uv run python manage.py test herodotus

# Type checking
npm run type-check  # From herodotus directory
uv run mypy . --config-file=mypy.ini  # From webapp directory
```

### API Endpoints
- `GET /herodotus/` - Timeline application page
- `GET /herodotus/api/events/` - List events (supports start_date/end_date filtering)
- `POST /herodotus/api/events/` - Create new event
- `GET|PUT|DELETE /herodotus/api/events/{id}/` - CRUD operations on specific events

## Configuration Notes

### TypeScript Configuration
- **Strict Type Checking**: Enabled with strict mode and additional checks
- **Module System**: ESNext with bundler resolution for Vite
- **Build Output**: Compiled to `static/herodotus/js/` for Django integration

### Vite Configuration
- **Django Integration**: Proxy configuration for API calls during development
- **Library Mode**: Builds as a library with named exports
- **Source Maps**: Enabled for debugging compiled TypeScript

### Django Integration
- **Authentication**: All API endpoints require authentication
- **CSRF Protection**: Integrated with Django's CSRF middleware
- **Static Files**: TypeScript builds to Django static files directory

## Development Notes

- The application uses Django's built-in authentication system
- TypeScript compilation outputs to Django's static files structure
- API responses follow Django REST Framework pagination standards
- Date parameters support both YYYY-MM-DD and YYYY-MM-DD HH:MM formats
- The application is designed for optimal performance with large datasets through viewport culling