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

The project uses modern Python tooling with `uv` for dependency management, `ruff` for linting/formatting, and `just` for task automation.

### Setup
```bash
# Install dependencies
just install

# View all available commands
just
```

### Database Management
```bash
# Reset database (development only)
just db-reset

# Run migrations
just migrate

# Create superuser
just superuser

# Backup database
just backup-db
```

### Running the Application
```bash
# Development server
just dev

# Production-like server
just serve
```

### Code Quality
```bash
# Run linting
just lint

# Format code
just format

# Check formatting without changes
just format-check

# Type checking
just typecheck

# Run all quality checks
just check

# Format and lint (fix issues)
just fix
```

### Docker
```bash
# Build and run with Docker
just docker-dev

# Or individually:
just docker-build
just docker-run
```

### Development Tools
```bash
# Django shell
just shell

# Interactive Python shell (bpython)
just bpython

# Run tests
just test

# Clean up generated files
just clean

# Show project status
just status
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
- **Dependency Management**: `uv` (modern Python package installer)
- **Django**: 5.1+
- **Key Dependencies**: requests, beautifulsoup4, Pillow, django-htmx, openai, playwright
- **Development Tools**: mypy, django-stubs, bpython, ruff

## Development Notes

- The application uses type hints and mypy for static type checking
- Code quality is enforced with ruff for linting and formatting
- Web scraping includes proxy rotation and retry logic for reliability
- Image processing happens on model save, which could be optimized
- The project includes backup scripts for the SQLite database
- Authentication is required for all views except login
- Task automation is handled by `just` commands

## Configuration

- **Command Loading**: 
  - Load commands from `.claude/commands`