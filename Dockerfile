FROM python:3.12

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

# Set uv environment variables
ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy

WORKDIR /app

# Copy uv configuration files
COPY pyproject.toml uv.lock ./

# Install dependencies with uv
RUN uv sync --frozen --no-dev

# Install Playwright browsers using uv run
RUN uv run playwright install-deps
RUN uv run playwright install chromium

COPY ./webapp .

EXPOSE 80

RUN mkdir -p /var/opt/babylon
VOLUME /var/opt/babylon


CMD ["sh", "-c", "uv run python manage.py migrate && uv run python manage.py runserver 0.0.0.0:80"]
