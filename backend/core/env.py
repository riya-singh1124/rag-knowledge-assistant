"""Typed environment variable helpers.

All configuration and every secret comes from the environment (optionally a
local .env file in development). Nothing sensitive is committed to the repo.
"""
from __future__ import annotations

import os
from urllib.parse import parse_qsl, unquote, urlparse


class ImproperlyConfigured(RuntimeError):
    pass


def env_str(name: str, default: str | None = None, *, required: bool = False) -> str | None:
    value = os.environ.get(name)
    if value is None or value == "":
        if required:
            raise ImproperlyConfigured(f"Environment variable {name} is required")
        return default
    return value


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int, *, min_value: int | None = None, max_value: int | None = None) -> int:
    raw = os.environ.get(name)
    value = default if raw in (None, "") else int(raw)
    if min_value is not None and value < min_value:
        raise ImproperlyConfigured(f"{name} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise ImproperlyConfigured(f"{name} must be <= {max_value}")
    return value


def env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return default if raw in (None, "") else float(raw)


def env_list(name: str, default: list[str] | None = None) -> list[str]:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return list(default or [])
    return [item.strip() for item in raw.split(",") if item.strip()]


def database_from_url(url: str) -> dict:
    """Parse DATABASE_URL (postgres://user:pass@host:5432/db or sqlite:///path).

    Query parameters (e.g. Neon's ?sslmode=require&channel_binding=require) are
    passed through to the driver as connection options.
    """
    parsed = urlparse(url)
    if parsed.scheme in {"postgres", "postgresql", "pgsql"}:
        options: dict[str, str | int] = {"connect_timeout": 10}
        options.update(dict(parse_qsl(parsed.query)))
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed.path.lstrip("/")),
            "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "localhost",
            "PORT": str(parsed.port or 5432),
            "CONN_MAX_AGE": 60,
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": options,
        }
    if parsed.scheme == "sqlite":
        path = parsed.path[1:] if parsed.path.startswith("//") else parsed.path.lstrip("/")
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": path or ":memory:"}
    raise ImproperlyConfigured(f"Unsupported DATABASE_URL scheme '{parsed.scheme}'")
