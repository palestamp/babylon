# Babylon Project Development Commands

# Default recipe shows available commands
default:
    @just --list

# Development environment setup
install:
    uv sync --dev

# Database operations
db-reset:
    #!/usr/bin/env bash
    cd webapp
    echo "Resetting database..."
    rm -f db.sqlite3
    find . -path "*/migrations/*.py" -not -name "__init__.py" -delete
    find . -path "*/migrations/*.pyc" -delete
    python manage.py makemigrations
    python manage.py migrate
    DJANGO_SUPERUSER_PASSWORD=admin python manage.py createsuperuser --no-input --email admin@gmail.com --username admin
    echo "Database reset complete!"

migrate:
    cd webapp && python manage.py makemigrations
    cd webapp && python manage.py migrate

superuser:
    cd webapp && DJANGO_SUPERUSER_PASSWORD=admin python manage.py createsuperuser --no-input --email admin@gmail.com --username admin

backup-db:
    cd webapp && ./backup_sqlite_selective.sh

# Development server
dev:
    cd webapp && DJANGO_DEVELOPMENT=1 python manage.py runserver

serve:
    cd webapp && python manage.py runserver 0.0.0.0:8921

# Code quality and analysis
lint:
    ruff check .

format:
    ruff format .

format-check:
    ruff format --check .

typecheck:
    cd webapp && mypy . --config-file=mypy.ini

# Combined quality checks
check: lint format-check typecheck
    @echo "All quality checks passed!"

fix: format lint
    @echo "Code formatted and linted!"

# Docker operations
docker-build:
    docker build -t babylon .

docker-run:
    docker run -p 8921:80 -v /var/opt/babylon:/var/opt/babylon babylon

docker-dev: docker-build docker-run

# Testing (when tests are added)
test:
    cd webapp && python manage.py test

test-coverage:
    cd webapp && coverage run --source='.' manage.py test && coverage report

# Development shell
shell:
    cd webapp && python manage.py shell

bpython:
    cd webapp && bpython

# Clean up
clean:
    find . -type f -name "*.pyc" -delete
    find . -type d -name "__pycache__" -delete
    find . -type d -name "*.egg-info" -exec rm -rf {} +
    find . -type f -name ".coverage" -delete

# Show project status
status:
    @echo "=== Project Status ==="
    @echo "Python version:"
    @python --version
    @echo "Dependencies status:"
    @uv pip list
    @echo "Git status:"
    @git status --short