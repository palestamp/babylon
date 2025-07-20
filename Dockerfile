FROM python:3.12

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# Copy dependency files
COPY pyproject.toml .

# Install dependencies with uv
RUN uv sync --frozen --no-dev

RUN playwright install-deps
RUN playwright install chromium

COPY ./webapp .

EXPOSE 80

RUN mkdir -p /var/opt/babylon
VOLUME /var/opt/babylon


CMD ["sh", "-c", "uv run python manage.py migrate && uv run python manage.py runserver 0.0.0.0:80"]
