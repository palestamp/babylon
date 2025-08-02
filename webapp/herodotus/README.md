# Herodotus - Historical Timeline Application

## Overview

Herodotus is a Django-based historical timeline application that allows users to map and explore historical events on an interactive, zoomable timeline. It features a TypeScript frontend with a Django REST API backend.

## Phase 2: Frontend Core - Implementation Complete ✅

This phase implements the core frontend functionality for the timeline application.

### Features Implemented

#### 🎨 Interactive Timeline
- **Zoom Controls**: Mouse wheel zoom with configurable zoom levels
- **Pan Navigation**: Click and drag to pan through time, keyboard arrow keys
- **Responsive Grid**: Adaptive time grid (years → months → days → hours)
- **Event Rendering**: HTML elements with absolute positioning for optimal performance

#### 🔧 Technical Architecture
- **TypeScript**: Full type safety with strict configuration
- **Vite Build System**: Modern build tooling with hot reload
- **Django Integration**: Seamless integration with Django authentication and CSRF
- **REST API**: Complete CRUD operations for events via Django REST Framework

#### 📱 User Interface
- **Event Cards**: Detailed view when zoomed in, compact dots when zoomed out
- **Navigation Controls**: "Today" button, zoom controls, add event functionality
- **Modal Dialogs**: Add/edit event forms with proper validation
- **Responsive Design**: Works on desktop and mobile devices

#### 🚀 Performance Features
- **Viewport Culling**: Only renders events visible in current viewport
- **Efficient DOM Management**: Dynamic creation/destruction of DOM elements
- **Smart Event Stacking**: Prevents overlapping events with track allocation
- **Debounced API Calls**: Optimized network requests during pan/zoom

### File Structure

```
webapp/herodotus/
├── package.json                    # TypeScript dependencies
├── tsconfig.json                   # TypeScript configuration  
├── vite.config.js                  # Build configuration
├── src/                           # TypeScript source
│   ├── main.ts                    # Entry point and app initialization
│   ├── timeline-container.ts      # Main timeline component
│   ├── event-renderer.ts          # Event rendering logic
│   ├── time-grid.ts              # Time grid system
│   ├── api-client.ts             # Django API integration
│   └── types.ts                  # TypeScript type definitions
├── static/herodotus/             # Django static files
│   ├── css/
│   │   └── timeline.css          # Timeline styles
│   └── js/
│       ├── timeline.js           # Compiled TypeScript
│       └── timeline.js.map       # Source maps
├── templates/herodotus/          # Django templates
│   ├── base.html                 # Base template
│   └── timeline.html             # Timeline page
├── models.py                     # Event model
├── serializers.py                # DRF serializers
├── views.py                      # API views + timeline view
├── urls.py                       # URL routing
└── tests.py                      # Comprehensive test suite (23 tests)
```

### API Endpoints

- `GET /herodotus/` - Timeline application page
- `GET /herodotus/api/events/` - List events with pagination and filtering
- `POST /herodotus/api/events/` - Create new event
- `GET /herodotus/api/events/{id}/` - Retrieve specific event
- `PUT /herodotus/api/events/{id}/` - Update event
- `DELETE /herodotus/api/events/{id}/` - Delete event

### Usage

#### Navigation
- **Zoom**: Mouse wheel or +/- keys
- **Pan**: Click and drag or arrow keys  
- **Add Event**: Right-click on timeline or "Add Event" button
- **View Event**: Click on event to view details
- **Edit Event**: Double-click on event to edit
- **Go to Today**: Press Home key or "Today" button

#### Development

```bash
# Install dependencies
npm install

# Build TypeScript
npm run build

# Development mode with hot reload
npm run dev

# Run Django server
DJANGO_DEVELOPMENT=1 uv run python manage.py runserver

# Run tests
DJANGO_DEVELOPMENT=1 uv run python manage.py test herodotus
```

### Next Steps (Phase 3: Interactions)

The foundation is now complete. Future phases will add:

1. **Event Creation/Editing**: Enhanced modal forms with better validation
2. **Drag-to-Adjust**: Direct manipulation of event timespans
3. **Event Categories**: Color coding and filtering by event types
4. **Keyboard Shortcuts**: Full keyboard navigation support
5. **Touch Optimizations**: Better mobile/tablet experience

### Test Coverage

✅ **23 tests passing** covering:
- Event model validation and ordering
- DRF serializer validation
- API endpoint CRUD operations
- Authentication and permissions
- Date range filtering and pagination
- Error handling and edge cases

This implementation provides a solid foundation for the historical timeline application with room for future enhancements while maintaining focus on performance and user experience.