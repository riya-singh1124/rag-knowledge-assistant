"""Django settings. Every value that differs between environments, and every
secret, is read from environment variables (see ../.env.example)."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from core.env import (
    ImproperlyConfigured,
    database_from_url,
    env_bool,
    env_float,
    env_int,
    env_list,
    env_str,
)

BASE_DIR = Path(__file__).resolve().parent.parent

# Load a local .env in development only; real deployments inject env vars.
try:  # pragma: no cover
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR.parent / ".env", override=False)
    load_dotenv(BASE_DIR / ".env", override=False)
except ImportError:  # pragma: no cover
    pass

# --- Core / security -------------------------------------------------------------
DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = env_str("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is false")
    SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", ["localhost", "127.0.0.1"])
# Render injects the service's public hostname.
if env_str("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(env_str("RENDER_EXTERNAL_HOSTNAME"))
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", [])

# Shared secret between the Next.js server and this API (empty = disabled).
API_KEY = env_str("API_KEY", "")

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
if env_bool("DJANGO_SECURE_PROXY_SSL", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "corsheaders",
    "knowledge",
]

MIDDLEWARE = [
    "core.middleware.RequestContextMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves admin static files in production
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

# --- Database (PostgreSQL + pgvector) ----------------------------------------------
DATABASES = {
    "default": database_from_url(
        env_str("DATABASE_URL", "postgres://rag:rag@localhost:5432/rag")
    )
}
# 0 closes the connection after each request, which lets serverless Postgres
# (e.g. Neon) scale to zero between visits.
if DATABASES["default"]["ENGINE"].endswith("postgresql"):
    DATABASES["default"]["CONN_MAX_AGE"] = env_int("DB_CONN_MAX_AGE", 60, min_value=0)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- CORS (only needed if the browser calls Django directly) --------------------------
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", ["http://localhost:3000"])
CORS_ALLOW_HEADERS = ["content-type", "x-api-key", "x-request-id"]
CORS_EXPOSE_HEADERS = ["x-request-id"]

# --- DRF ----------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["core.permissions.HasApiKey"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"]
    + (["rest_framework.renderers.BrowsableAPIRenderer"] if DEBUG else []),
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "EXCEPTION_HANDLER": "core.exceptions.api_exception_handler",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.LimitOffsetPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_THROTTLE_CLASSES": ["core.throttling.ClientIPScopedRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "query": env_str("THROTTLE_QUERY", "30/min"),
        "upload": env_str("THROTTLE_UPLOAD", "10/min"),
        "read": env_str("THROTTLE_READ", "120/min"),
    },
    "UNAUTHENTICATED_USER": None,
}

# --- Upload limits -----------------------------------------------------------------
MAX_UPLOAD_BYTES = env_int("MAX_UPLOAD_BYTES", 10 * 1024 * 1024, min_value=1024)
MAX_DOCUMENT_CHARS = env_int("MAX_DOCUMENT_CHARS", 2_000_000, min_value=1000)
MAX_PDF_PAGES = env_int("MAX_PDF_PAGES", 500, min_value=1)
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_UPLOAD_BYTES + 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = MAX_UPLOAD_BYTES

# --- RAG configuration ----------------------------------------------------------------
RAG = {
    "EMBEDDING_PROVIDER": env_str("EMBEDDING_PROVIDER", "openai"),
    "LLM_PROVIDER": env_str("LLM_PROVIDER", "openai"),
    # Chat providers a client may pick per request.
    "ENABLED_LLM_PROVIDERS": env_list("ENABLED_LLM_PROVIDERS", ["gemini", "openai", "anthropic", "local"]),
    "EMBEDDING_DIMENSIONS": env_int("EMBEDDING_DIMENSIONS", 1536, min_value=8, max_value=2000),
    "EMBED_BATCH_SIZE": env_int("EMBED_BATCH_SIZE", 64, min_value=1, max_value=2048),
    "CHUNK_SIZE_TOKENS": env_int("CHUNK_SIZE_TOKENS", 400, min_value=64, max_value=4000),
    "CHUNK_OVERLAP_TOKENS": env_int("CHUNK_OVERLAP_TOKENS", 60, min_value=0, max_value=1000),
    "DEFAULT_TOP_K": env_int("DEFAULT_TOP_K", 5, min_value=1, max_value=20),
    "MAX_TOP_K": env_int("MAX_TOP_K", 20, min_value=1, max_value=50),
    "MIN_SIMILARITY": env_float("MIN_SIMILARITY", 0.25),
    "MAX_CONTEXT_TOKENS": env_int("MAX_CONTEXT_TOKENS", 6000, min_value=500),
    "MAX_QUESTION_CHARS": env_int("MAX_QUESTION_CHARS", 2000, min_value=10),
    "LOG_QUESTION_TEXT": env_bool("LOG_QUESTION_TEXT", False),
    "MODEL_PRICING_JSON": env_str("MODEL_PRICING_JSON", ""),
    "OPENAI_API_KEY": env_str("OPENAI_API_KEY"),
    "ANTHROPIC_API_KEY": env_str("ANTHROPIC_API_KEY"),
    "OPENAI_EMBEDDING_MODEL": env_str("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
    "OPENAI_CHAT_MODEL": env_str("OPENAI_CHAT_MODEL", "gpt-4o-mini"),
    "ANTHROPIC_CHAT_MODEL": env_str("ANTHROPIC_CHAT_MODEL", "claude-sonnet-5-5"),
    "GEMINI_API_KEY": env_str("GEMINI_API_KEY"),
    "GEMINI_BASE_URL": env_str("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
    "GEMINI_CHAT_MODEL": env_str("GEMINI_CHAT_MODEL", "gemini-3.8-flash"),
    "GEMINI_EMBEDDING_MODEL": env_str("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001"),
    "GEMINI_REASONING_EFFORT": env_str("GEMINI_REASONING_EFFORT", "low"),
    # Free-tier Gemini usage costs $0; set false (and MODEL_PRICING_JSON) if billing is enabled.
    "GEMINI_FREE_TIER": env_bool("GEMINI_FREE_TIER", True),
    "LLM_TIMEOUT_S": env_float("LLM_TIMEOUT_S", 30.0),
    "LLM_MAX_RETRIES": env_int("LLM_MAX_RETRIES", 2, min_value=0, max_value=5),
    "LLM_MAX_OUTPUT_TOKENS": env_int("LLM_MAX_OUTPUT_TOKENS", 700, min_value=16),
    "LLM_TEMPERATURE": env_str("LLM_TEMPERATURE", "0.1"),
}

# --- Public demo guardrails -----------------------------------------------------------
# A hosted portfolio demo is open to anyone, so spending and storage are capped.
DEMO = {
    "MODE": env_bool("DEMO_MODE", False),
    "ALLOW_UPLOADS": env_bool("ALLOW_UPLOADS", True),
    # Max visitor-uploaded documents kept at once (pinned samples don't count). 0 = unlimited.
    "MAX_DOCUMENTS": env_int("MAX_DOCUMENTS", 0, min_value=0),
    # Visitor uploads older than this are pruned on the next upload. 0 = keep forever.
    "VISITOR_DOC_TTL_HOURS": env_int("VISITOR_DOC_TTL_HOURS", 0, min_value=0),
    # Hard stop on model spend per UTC day (queries + indexing). 0 = unlimited.
    "DAILY_BUDGET_USD": Decimal(env_str("DAILY_BUDGET_USD", "0") or "0"),
}
# Documents in this folder are indexed (and pinned) by `manage.py seed_demo`.
SEED_DIR = Path(env_str("SEED_DIR", str(BASE_DIR / "seed_data")))

# --- Logging (structured JSON to stdout) ------------------------------------------------
LOG_LEVEL = env_str("LOG_LEVEL", "INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "core.logging.JsonFormatter"},
        "plain": {"format": "%(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "stdout": {
            "class": "logging.StreamHandler",
            "formatter": "plain" if env_bool("LOG_PLAIN", False) else "json",
        }
    },
    "root": {"handlers": ["stdout"], "level": LOG_LEVEL},
    "loggers": {
        "django": {"handlers": ["stdout"], "level": "WARNING", "propagate": False},
        # Access logging is done by RequestContextMiddleware.
        "django.server": {"handlers": [], "level": "ERROR", "propagate": False},
        "django.request": {"handlers": [], "level": "ERROR", "propagate": False},
        "httpx": {"level": "WARNING"},
        "openai": {"level": "WARNING"},
        "anthropic": {"level": "WARNING"},
    },
}

# --- i18n / static ------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
