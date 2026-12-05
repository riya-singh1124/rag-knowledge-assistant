"""Test settings: SQLite in memory, offline providers, no secrets required."""
import os

os.environ["DJANGO_SECRET_KEY"] = "test-secret-key"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["EMBEDDING_PROVIDER"] = "local"
os.environ["LLM_PROVIDER"] = "local"
os.environ["EMBEDDING_DIMENSIONS"] = "1024"
os.environ["MIN_SIMILARITY"] = "0.1"
os.environ["API_KEY"] = ""

from .settings import *  # noqa: E402,F401,F403

REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {"query": "1000/min", "upload": "1000/min", "read": "1000/min"}}  # noqa: F405
LOGGING = {"version": 1, "disable_existing_loggers": False}
