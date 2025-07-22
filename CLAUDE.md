# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Babylon is a Django-based personal library management application that tracks books, their prices, and purchase information. The main components include:

- **Book Management**: Track books with ISBN, title, author, purchase info, and reading status
- **Price Tracking**: Automated price monitoring via web scraping (BookFinder.com)
- **Image Processing**: Automatic thumbnail generation and border color extraction
- **Search & Filtering**: Search books by title, author, or tags in descriptions
- **Web Scraping**: Multiple data sources (BookFinder, Goodreads, OpenLibrary) for book information

## Development Commands

### Environment Setup
```bash
# Install dependencies with uv
uv sync

# Install development dependencies
uv sync --group dev
```

### Database Management
```bash
# Reset database (development only)
cd webapp && ./reinit.sh

# Run migrations
cd webapp && uv run python manage.py makemigrations
cd webapp && uv run python manage.py migrate

# Create superuser
cd webapp && DJANGO_SUPERUSER_PASSWORD=admin uv run python manage.py createsuperuser --no-input --email admin@gmail.com --username admin
```

### Running the Application
```bash
# Development server
cd webapp && DJANGO_DEVELOPMENT=1 uv run python manage.py runserver

# Production-like server
cd webapp && uv run python manage.py runserver 0.0.0.0:8921
```

### Type Checking and Linting
```bash
# MyPy type checking
cd webapp && uv run mypy . --config-file=mypy.ini

# The project notes integrating Ruff linter is a todo item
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

### Key Models (library/models.py)
- **Book**: Core model with ISBN, metadata, purchase info, and image handling
- **PriceUpdate**: Historical price tracking data
- **ImageData**: Stores original and thumbnail images as binary data

### Data Population and Scraping (library/populate/)
- **BookInfoProvider**: Orchestrates multiple data sources for book information
- **BookFinderScraper**: Web scraper for price data from BookFinder.com
- **goodreads.py**: Integration with Goodreads API
- **open_library_client.py**: OpenLibrary API client
- **proxies.py**: Proxy rotation for web scraping

### Services (library/services/)
- **PriceUpdater**: Handles automated price updates for books
- **BookSearch**: Implements search functionality across book data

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
- **Key Dependencies**: requests, beautifulsoup4, Pillow, django-htmx
- **Development Tools**: mypy, django-stubs, bpython

## Development Notes

- The application uses type hints and mypy for static type checking
- Web scraping includes proxy rotation and retry logic for reliability
- Image processing happens on model save, which could be optimized
- The project includes backup scripts for the SQLite database
- Authentication is required for all views except login

## Configuration

- **Command Loading**: 
  - Load commands from `.claude/commands`