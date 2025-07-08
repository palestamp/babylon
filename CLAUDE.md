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

### Database Management
```bash
# Reset database (development only)
cd webapp && ./reinit.sh

# Run migrations
cd webapp && python manage.py makemigrations
cd webapp && python manage.py migrate

# Create superuser
cd webapp && DJANGO_SUPERUSER_PASSWORD=admin python manage.py createsuperuser --no-input --email admin@gmail.com --username admin
```

### Running the Application
```bash
# Development server
cd webapp && DJANGO_DEVELOPMENT=1 python manage.py runserver

# Production-like server
cd webapp && python manage.py runserver 0.0.0.0:8921
```

### Type Checking and Linting
```bash
# MyPy type checking
cd webapp && mypy . --config-file=mypy.ini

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

### Data Population (library/populate/)
- **AIBookInfoProvider**: AI-powered book information provider using OpenAI and Anthropic models
- **OpenAI/Anthropic Integration**: Web search-enabled AI models for book data and pricing
- **Legacy Support**: Backward compatibility maintained through aliases

### Services (library/services/)
- **PriceUpdater**: Handles automated price updates for books
- **BookEventsReader**: Manages book-related events and history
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
- **Django**: 5.1+
- **Key Dependencies**: requests, beautifulsoup4, Pillow, django-htmx
- **Development Tools**: mypy, django-stubs, bpython
- **AI Integration**: openai, anthropic (for AI-powered book information)

## Development Notes

- The application uses type hints and mypy for static type checking
- AI-powered book information retrieval with web search capabilities
- Image processing happens on model save, which could be optimized
- The project includes backup scripts for the SQLite database
- Authentication is required for all views except login

## AI Configuration

For AI-powered book information retrieval, set environment variables:
```bash
export OPENAI_API_KEY="your-openai-api-key"
export ANTHROPIC_API_KEY="your-anthropic-api-key"
```

The system will use available AI providers (OpenAI and/or Anthropic) for:
- Book metadata extraction from ISBN or Goodreads ID
- Current pricing information from multiple online retailers
- Intelligent data merging from multiple sources

## Configuration

- **Command Loading**: 
  - Load commands from `.claude/commands`