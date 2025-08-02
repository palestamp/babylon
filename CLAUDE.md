# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Babylon is a Django-based personal library management application that tracks books, reviews, and market items. The main components include:

- **Book Management**: Track books with ISBN, title, author, purchase info, and reading status
- **Review System**: Track reading progress with ratings and review dates
- **AI Features**: Semantic search, book recommendations, and description enhancement using OpenAI
- **Image Processing**: Automatic thumbnail generation and border color extraction
- **Search & Filtering**: Advanced search with special tags (#read, #5star, etc.) and sorting options
- **Web Scraping**: Multiple data sources (BookFinder, Goodreads, OpenLibrary) for book information
- **Market Monitoring**: Vinted scraper for tracking marketplace items with scheduled searches

## Development Commands

IMPORTANT: all manage.py commands MUST be called from `PROJECT_ROOT/webapp` directory.

### Environment Setup
```bash
# Install dependencies with uv
uv sync

# Install development dependencies
uv sync --dev
```

### Database Management
```bash
# Run migrations
DJANGO_DEVELOPMENT=1 uv run python manage.py makemigrations
DJANGO_DEVELOPMENT=1 uv run python manage.py migrate

# Create superuser
DJANGO_DEVELOPMENT=1 DJANGO_SUPERUSER_PASSWORD=admin uv run python manage.py createsuperuser --no-input --email admin@gmail.com --username admin

# Generate API token for scraper
DJANGO_DEVELOPMENT=1 uv run python manage.py generate_api_token admin

# Database reinitialization (from webapp/ directory)
./reinit.sh
```

### Running the Application
```bash
# Development server
DJANGO_DEVELOPMENT=1 uv run python manage.py runserver

# Production-like server
uv run python manage.py runserver 0.0.0.0:8921
```

### Type Checking and Linting
```bash
# MyPy type checking (from webapp/ directory)
uv run mypy . --config-file=mypy.ini

# Testing
DJANGO_DEVELOPMENT=1 uv run python manage.py test
DJANGO_DEVELOPMENT=1 uv run python manage.py check
```

### Docker
```bash
# Build and run with Docker
docker build -t babylon .
docker run -p 8921:80 -v /var/opt/babylon:/var/opt/babylon babylon
```

## Architecture and Code Structure

### Django App Structure
- **webapp/**: Main Django project directory
  - **webapp/**: Django project settings and configuration
  - **library/**: Primary Django app containing all book-related functionality
  - **scraper/**: Secondary Django app for marketplace item monitoring
  - **herodotus/**: Empty Django app (placeholder)

### Key Models

**library/models.py:**
- **Book**: Core model with ISBN, metadata, purchase info, and image handling
- **Review**: Reading progress tracking with ratings (1-5 stars) and read dates
- **ImageData**: Stores original and thumbnail images as binary data
- **BookEmbedding**: AI-generated embeddings for semantic search
- **BookRecommendation**: AI-generated book recommendations

**scraper/models.py:**
- **SavedSearch**: Scheduled Vinted searches with execution timing
- **FoundItem**: Items discovered through marketplace monitoring

### Data Population and Scraping (library/populate/)
- **bookfinder_scraper.py**: Web scraper for price data from BookFinder.com
- **goodreads.py**: Integration with Goodreads API
- **open_library_client.py**: OpenLibrary API client
- **models.py**: Data models for scraping operations

### Services (library/services/)
- **book_search.py**: Advanced search with special tags (#read, #5star, #by:rating, etc.)
- **book_embedder.py**: AI-powered semantic embedding generation
- **semantic_recommender.py**: AI-based book recommendation system
- **description_improver.py**: AI-enhanced book descriptions
- **book_events.py**: Event handling and notifications

### Frontend Technology
- **HTMX**: Used for dynamic page updates without full page reloads
- **Vega-Lite**: Data visualization for price trends and library statistics
- **Bootstrap**: CSS framework (noted as needing maintainable version)

## Database Configuration

- **Development**: SQLite database in `webapp/db.sqlite3` (set `DJANGO_DEVELOPMENT=1`)
- **Production**: SQLite database in `/var/opt/babylon/db.sqlite3`
- Uses Django's built-in authentication with `LoginRequiredMiddleware`

## Image Processing

The application automatically:
1. Downloads book cover images from provided URLs or ISBN-based fallbacks
2. Extracts dominant border colors for UI theming
3. Generates thumbnails (200x200px) stored as binary data
4. Serves images through Django views with proper caching

## Environment and Dependencies

- **Python**: 3.12
- **Package Manager**: uv (defined in pyproject.toml)
- **Django**: 5.1+
- **Key Dependencies**: requests, beautifulsoup4, Pillow, django-htmx, openai, playwright, pyvinted, djangorestframework
- **Development Tools**: mypy, django-stubs, bpython

## Development Notes

- The application uses type hints and mypy for static type checking
- AI features powered by OpenAI for embeddings, recommendations, and descriptions
- Advanced search system with special tags and sorting capabilities
- Web scraping includes marketplace monitoring with scheduled searches
- Image processing happens on model save with color extraction
- The project includes backup scripts for the SQLite database
- Authentication is required for all views except login

## Management Commands

**Library App Commands:**
- `generate_embeddings.py`: Generate AI embeddings for semantic search
- `generate_recommendations.py`: Create AI-based book recommendations
- `improve_description.py`: Enhance book descriptions using AI

**Scraper App Commands:**
- `execute_due_searches.py`: Run scheduled Vinted searches
- `generate_api_token.py`: Create API tokens for authentication

## Configuration

- **Environment Variables**: Use `DJANGO_DEVELOPMENT=1` for development mode
- **MyPy Configuration**: Located in `webapp/mypy.ini`
- **Command Loading**: Load commands from `.claude/commands`