"""
Django settings for webapp project.

Deployment settings come from environment variables (see "Configuration" in README.md).
Set DJANGO_DEVELOPMENT=1 for local development: DEBUG on, a throwaway secret key
and a database in the project directory.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_list(name: str) -> list[str]:
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


DEVELOPMENT = os.environ.get("DJANGO_DEVELOPMENT", "0") == "1"

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = env_bool("DJANGO_DEBUG", DEVELOPMENT)

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEVELOPMENT:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set (or DJANGO_DEVELOPMENT=1 for local development)")
    SECRET_KEY = "django-insecure-development-only-key"

ALLOWED_HOSTS: list[str] = env_list("DJANGO_ALLOWED_HOSTS") or (["127.0.0.1"] if DEVELOPMENT else [])
CSRF_TRUSTED_ORIGINS: list[str] = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# HTTPS hardening: on in production, off in development. Each flag can be overridden.
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", not DEVELOPMENT)
SESSION_COOKIE_SECURE = env_bool("DJANGO_SESSION_COOKIE_SECURE", not DEVELOPMENT)
CSRF_COOKIE_SECURE = env_bool("DJANGO_CSRF_COOKIE_SECURE", not DEVELOPMENT)
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_SECURE_HSTS_SECONDS", "0" if DEVELOPMENT else "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", SECURE_HSTS_SECONDS > 0)
SECURE_HSTS_PRELOAD = env_bool("DJANGO_SECURE_HSTS_PRELOAD", False)
# Browser preload lists are hard to leave again, so preload is a deliberate opt-in (W021).
SILENCED_SYSTEM_CHECKS = [] if SECURE_HSTS_PRELOAD else ["security.W021"]
# Only enable behind a reverse proxy that sets X-Forwarded-Proto and strips it from client requests.
if env_bool("DJANGO_BEHIND_PROXY", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")


# Application definition

INSTALLED_APPS = [
    "webapp.admin_panel.apps.PanelConfig",  # django.contrib.admin
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "strawberry_django",
    "django_htmx",
    "django_lexorank",
    "oauth2_provider",
    "library.apps.LibraryConfig",
    "planner.apps.PlannerConfig",
    "training.apps.TrainingConfig",
    "lexicon.apps.LexiconConfig",
    "herodotus.apps.HerodotusConfig",
    "tasks.apps.TasksConfig",
    "django_tasks_db",
]

MIDDLEWARE = [
    "webapp.middleware.HealthCheckMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    "webapp.middleware.AppAccessMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
]

TEST_RUNNER = "webapp.test_runner.StrictRunner"  # deprecations of the next Django fail the run

ROOT_URLCONF = "webapp.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "webapp/templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "webapp.context_processors.feedback",
            ],
            "libraries": {"panel": "webapp.admin_panel.tags"},
        },
    },
]

LOGIN_REDIRECT_URL = "home"

# Herodotus's API (the only one built with Django REST Framework). Its views skip LoginRequiredMiddleware, so the
# permission class is what closes them (herodotus/access.py).
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["herodotus.access.CanOpenHerodotus"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 200,
}

# OAuth for the MCP connector (claude.ai signs in through the normal Babylon login); PKCE is required.
OAUTH2_PROVIDER = {
    "SCOPES": {
        "library:read": "See your books, reads, reviews and lists",
        "library:write": "Add books, log reads and record recommendations",
        "planner:read": "See your plan: events, chains, steps and free time",
        "planner:write": "Add and change events and chains, tick work off, move and undo",
        "training:read": "See your training programs and workouts, and the exercise catalogue",
        "training:write": "Build your training programs and workouts, and add exercises to the catalogue",
    },
    "DEFAULT_SCOPES": ["library:read", "planner:read"],
    "ACCESS_TOKEN_EXPIRE_SECONDS": 60 * 60,
    "REFRESH_TOKEN_EXPIRE_SECONDS": 90 * 24 * 60 * 60,
    "ROTATE_REFRESH_TOKEN": True,
    "ALLOWED_REDIRECT_URI_SCHEMES": ["https", "http"] if DEVELOPMENT else ["https"],
    "REFRESH_TOKEN_REUSE_PROTECTION": True,
    # RFC 9700 (OAuth security best practice): PKCE S256 only, tokens never in the URL, hashed storage
    "COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PASSWORD_GRANT": True,
    "COMPLIANT_BCP_RFC9700_PKCE_METHOD": True,
    "COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT": True,
    "COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS": True,
    "COMPLIANT_BCP_RFC9700_TOKEN_STORAGE": True,
    "COMPLIANT_BCP_RFC9700_REFRESH_TOKEN": True,
    "COMPLIANT_BCP_RFC9700_REDIRECT_URI_SCHEME": True,
    "COMPLIANT_BCP_RFC9700_REDIRECT_URI_MATCHING": True,
    "COMPLIANT_BCP_RFC9700_PKCE_REQUIRED": True,
}
LOGOUT_REDIRECT_URL = "home"

WSGI_APPLICATION = "webapp.wsgi.application"


# Database
# https://docs.djangoproject.com/en/5.0/ref/settings/#databases

DATABASE_PATH: str = os.environ.get(
    "DATABASE_PATH",
    str(BASE_DIR / "db.sqlite3") if DEVELOPMENT else "/var/opt/babylon/db.sqlite3",
)
DUTCH_DATABASE_PATH: str = os.environ.get("DUTCH_DATABASE_PATH", str(Path(DATABASE_PATH).with_name("dutch.sqlite3")))
ENGLISH_DATABASE_PATH: str = os.environ.get(
    "ENGLISH_DATABASE_PATH", str(Path(DATABASE_PATH).with_name("english.sqlite3"))
)


def _words_database(path: str) -> dict[str, object]:
    """A dictionary's words: rebuilt from downloads by `import_lexicon`, so it needs no backup, and its long import never
    holds the main database's write lock. No `temp_store=MEMORY`: the English import keeps a large temporary table."""
    return {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": path,
        "OPTIONS": {
            "transaction_mode": "IMMEDIATE",
            "timeout": 5,
            "init_command": (
                "PRAGMA journal_mode=WAL;"
                "PRAGMA synchronous=NORMAL;"
                "PRAGMA busy_timeout=5000;"
                "PRAGMA foreign_keys=ON;"
                "PRAGMA cache_size=-20000;"
            ),
        },
    }


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATABASE_PATH,
        "OPTIONS": {
            # Take the write lock up front so concurrent writers queue on busy_timeout instead of failing
            # with "database is locked" halfway through a transaction.
            "transaction_mode": "IMMEDIATE",
            "timeout": 5,  # seconds; sqlite3's busy timeout
            "init_command": (
                "PRAGMA journal_mode=WAL;"
                "PRAGMA synchronous=NORMAL;"
                "PRAGMA busy_timeout=5000;"
                "PRAGMA foreign_keys=ON;"
                "PRAGMA cache_size=-20000;"  # 20 MB
                "PRAGMA temp_store=MEMORY;"
            ),
        },
    },
    # The dictionaries' words, a database each (`lexicon/routers.py`)
    "dutch": _words_database(DUTCH_DATABASE_PATH),
    "english": _words_database(ENGLISH_DATABASE_PATH),
}
DATABASE_ROUTERS = ["lexicon.routers.LexiconRouter"]


# Password validation
# https://docs.djangoproject.com/en/5.0/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

INTERNAL_IPS = [
    "127.0.0.1",
]

# Internationalization
# https://docs.djangoproject.com/en/5.0/topics/i18n/

LANGUAGE_CODE = "en-us"
DATE_FORMAT = "Y-m-d"


TIME_ZONE = "Europe/Amsterdam"

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.0/howto/static-files/

STATIC_URL = "static/"
# Assets shared by every page (the Babylon stylesheet, htmx, Alpine, favicon, title font) live in the project;
# each app keeps its own under <app>/static/<app>/.
STATICFILES_DIRS = [BASE_DIR / "webapp/static"]
STATIC_ROOT = Path(os.environ.get("STATIC_ROOT", BASE_DIR / "staticfiles"))
# Hashed, compressed files served by WhiteNoise. Needs `collectstatic`, so development and tests keep the default.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEVELOPMENT
            else "webapp.storage.StaticFilesStorage"
        )
    },
}

# Default primary key field type
# https://docs.djangoproject.com/en/5.0/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGGING = {
    "version": 1,  # the dictConfig format version
    "disable_existing_loggers": False,  # retain the default loggers
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "level": "DEBUG",
            "formatter": "simple",
        },
    },
    "loggers": {
        "": {
            "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO").upper(),
            "handlers": ["console"],
        },
        # they log every start, finish and look at the queue; failures still show
        "django.tasks": {"level": "WARNING"},
        "django_tasks_db": {"level": "WARNING"},
    },
    "formatters": {
        "simple": {
            "format": "{levelname} {message}",
            "style": "{",
        },
    },
}


# Contact address sent in the User-Agent to Open Library (API users are asked to identify themselves)
BOOK_INFO_CONTACT_EMAIL = os.environ.get("BABYLON_CONTACT_EMAIL", "")

# Feedback box (webapp/feedback.py): a message typed in the corner of a library or planner page becomes an issue
# in this repository, labelled app:library or app:planner. Without a token the box is not shown.
FEEDBACK_GITHUB_TOKEN = os.environ.get("GITHUB_FEEDBACK_TOKEN", "")
FEEDBACK_GITHUB_REPO = os.environ.get("GITHUB_FEEDBACK_REPO", "palestamp/babylon")


# Planner: the energy economy of activities marked draining. A chain block is at most PLANNER_MAX_BLOCK_MINUTES
# long and a day holds at most PLANNER_MAX_DAILY_MINUTES of chain work (0 turns a limit off); after any
# draining block (a fixed event counts as at most a full block) rest is PLANNER_REST_MINUTES_PER_HOUR per hour.
PLANNER_MAX_BLOCK_MINUTES = int(os.environ.get("PLANNER_MAX_BLOCK_MINUTES", "120"))
PLANNER_MAX_DAILY_MINUTES = int(os.environ.get("PLANNER_MAX_DAILY_MINUTES", "300"))
PLANNER_REST_MINUTES_PER_HOUR = int(os.environ.get("PLANNER_REST_MINUTES_PER_HOUR", "15"))

# Planner: events you invite GOOGLE_CALENDAR_ID (a Google account) to are imported, read-only
# (planner/services/google_sync.py). The service account's JSON key is GOOGLE_SERVICE_ACCOUNT_FILE; the calendar is
# shared with that service account ("See all event details"). Off unless both are set. How often it syncs is the
# task sync_google_calendar in the admin (/admin/tasks/).
GOOGLE_SERVICE_ACCOUNT_FILE = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "")
GOOGLE_CALENDAR_ID = os.environ.get("GOOGLE_CALENDAR_ID", "")
# Planner: a calendar shared with the same service account as "See only free/busy (hide details)", such as that of your
# work: chains are planned around the time it is busy (planner/services/work_calendar.py). Off without it.
GOOGLE_WORK_CALENDAR_ID = os.environ.get("GOOGLE_WORK_CALENDAR_ID", "")

# OpenAI (library.services.ai). Without a key AI features are off and the rest of the app works.
# The dictionaries: where `import_lexicon` keeps the files it downloads (and looks for GiGaNT-Molex), and the
# optional Google Cloud Translation key for words the open sources leave without a translation.
LEXICON_SOURCES_DIR: str = os.environ.get("LEXICON_SOURCES_DIR", str(Path(DATABASE_PATH).with_name("lexicon-sources")))
GOOGLE_TRANSLATE_API_KEY = os.environ.get("GOOGLE_TRANSLATE_API_KEY", "")

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "")
OPENAI_TIMEOUT = float(os.environ.get("OPENAI_TIMEOUT", "30"))
OPENAI_MAX_RETRIES = int(os.environ.get("OPENAI_MAX_RETRIES", "2"))
AI_EMBEDDING_MODEL = os.environ.get("AI_EMBEDDING_MODEL", "text-embedding-3-large")
AI_EMBEDDING_BATCH_SIZE = int(os.environ.get("AI_EMBEDDING_BATCH_SIZE", "100"))
AI_CHAT_MODEL = os.environ.get("AI_CHAT_MODEL", "gpt-4o-mini")
AI_MEAL_MODEL = os.environ.get("AI_MEAL_MODEL", "gpt-6.1-terra")
AI_MEAL_DAILY_LIMIT = int(os.environ.get("AI_MEAL_DAILY_LIMIT", "20"))  # estimates a person may ask for in a day
# US dollars per million tokens of AI_MEAL_MODEL, for the spending shown in the admin
AI_MEAL_INPUT_PRICE = os.environ.get("AI_MEAL_INPUT_PRICE", "1")
AI_MEAL_OUTPUT_PRICE = os.environ.get("AI_MEAL_OUTPUT_PRICE", "5")
AI_MEAL_SPEECH_MODEL = os.environ.get("AI_MEAL_SPEECH_MODEL", "gpt-transcribe")  # turns a spoken meal into its note
AI_MEAL_SPEECH_PRICE = os.environ.get("AI_MEAL_SPEECH_PRICE", "0.0045")  # US dollars per minute of recording
# `#about:"..."` search: at most AI_SEARCH_LIMIT books, and only those within AI_SEARCH_MARGIN (cosine)
# of the best match; scores between a query and books sit in a narrow band, so an absolute cutoff is brittle.
AI_SEARCH_LIMIT = int(os.environ.get("AI_SEARCH_LIMIT", "40"))
AI_SEARCH_MARGIN = float(os.environ.get("AI_SEARCH_MARGIN", "0.15"))
# Finding a table of contents is search-grounded extraction, not deep reasoning,
# so a small model is enough (the user reviews the result); raise it to trade cost for accuracy.
AI_WORKS_MODEL = os.environ.get("WORKS_RESEARCH_MODEL", "gpt-6-luna")

# Reading budget (library/services/reading_budget.py): reading earns book money. Off without a start date.
READING_BUDGET_START = os.environ.get("READING_BUDGET_START", "")  # ISO date; reads and purchases before it don't count
READING_BUDGET_CENTS_PER_PAGE = float(os.environ.get("READING_BUDGET_CENTS_PER_PAGE", "3"))
READING_BUDGET_INITIAL = int(os.environ.get("READING_BUDGET_INITIAL", "0"))  # cents
READING_BUDGET_SEED = os.environ.get("READING_BUDGET_SEED", "") or SECRET_KEY  # keeps the random draws unpredictable

# Background tasks: enqueued in the database, run by one worker process (`manage.py run_worker`, the `tasks` app).
TASKS = {"default": {"BACKEND": "django_tasks_db.DatabaseBackend"}}
