"""
Application settings.

All configuration (database URL, debug flag, ...) lives in ONE place: the
`Settings` class below. Values are read automatically from environment
variables or from the `.env` file in the project root.

Android analogy: this is like `BuildConfig` / `local.properties` - values that
change per environment (dev, staging, production) and must never be hard-coded.
"""

from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Absolute path of the project root folder (movie-explorer-api/).
# __file__ is this file: app/core/config.py -> go up 3 levels.
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """
    Each attribute maps to an environment variable with the same name
    (case-insensitive). Example: `database_url` <- DATABASE_URL.

    Pydantic validates the types for us: if DEBUG=hello is in .env,
    the app refuses to start with a clear error instead of failing later.
    """

    app_name: str = "Movie Explorer API"
    debug: bool = False

    # WHERE is this copy of the app running?
    #   "development" -> your Mac (default, so nothing changes locally)
    #   "production"  -> the real server on the internet (set ENVIRONMENT=production there)
    # `Literal[...]` means ONLY these two strings are allowed; a typo such as
    # ENVIRONMENT=prod makes the app refuse to start (good: fail loudly, early).
    environment: Literal["development", "production"] = "development"

    # Secret key that protects the WRITE endpoints (create / edit / delete movies).
    # Clients must send it in the `X-API-Key` header (see app/api/deps.py).
    #   - Empty (None) on your Mac: writes stay open, so local work is easy.
    #   - REQUIRED in production: see `check_production_settings` below.
    # Android analogy: a secret you keep in `local.properties`, never in git.
    admin_api_key: str | None = None

    # No default value -> this setting is REQUIRED. The app will not start without it.
    database_url: str

    # Only needed when running the tests (pytest).
    test_database_url: str | None = None

    # Connection pool size. pool_size + max_overflow must be AT LEAST FastAPI's
    # worker-thread count (40), otherwise a burst of requests can deadlock
    # (see app/core/database.py). PostgreSQL allows 100 connections by default.
    # In production we use Neon's DIRECT connection (not its "-pooler" URL),
    # which allows ~100 connections even on the free plan, so 20 + 20 fits.
    db_pool_size: int = 20
    db_max_overflow: int = 20

    # All business endpoints are grouped under this prefix, e.g. /api/v1/movies.
    # Versioning lets you ship /api/v2 later without breaking old app versions.
    api_v1_prefix: str = "/api/v1"

    # Tell pydantic-settings where the .env file is.
    # Priority: a REAL environment variable wins over the same key in .env.
    # That's how production works: the server has no .env file at all, the
    # values are typed into the hosting dashboard (Render) as env variables.
    #
    # hide_input_in_errors=True: if a setting is invalid, the error message
    # must NOT print the values (they include the database password and the
    # admin key, and server logs are often shared or screenshotted).
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        hide_input_in_errors=True,
    )

    @field_validator("database_url", "test_database_url")
    @classmethod
    def use_psycopg_driver(cls, url: str | None) -> str | None:
        """
        Make sure the URL tells SQLAlchemy to use psycopg 3 (our driver).

        Cloud databases (Neon, Render, Supabase, ...) give you a URL like
            postgresql://user:pass@host/db      or   postgres://user:pass@host/db
        but SQLAlchemy needs the driver name in it:
            postgresql+psycopg://user:pass@host/db
        Without this, SQLAlchemy would look for the OLD driver (psycopg2) and
        crash on the server. So we fix the prefix here and you can paste the
        URL exactly as the provider shows it.
        """
        if url is None:
            return None

        if url.startswith("postgres://"):
            # "postgres://" is an old alias; SQLAlchemy doesn't accept it at all.
            return "postgresql+psycopg://" + url[len("postgres://"):]

        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://"):]

        # Already "postgresql+psycopg://..." (our local .env) -> keep as is.
        return url

    @model_validator(mode="after")
    def check_production_settings(self) -> "Settings":
        """
        Safety checks that run once, after ALL settings are loaded.

        If the server is started in production WITHOUT an admin key, every
        stranger on the internet could delete your movies. Better to crash at
        startup with a clear message than to run unprotected.
        """
        if self.environment == "production":
            if not self.admin_api_key:
                raise ValueError(
                    "ADMIN_API_KEY must be set when ENVIRONMENT=production "
                    "(it protects create/edit/delete)."
                )
            if len(self.admin_api_key) < 32:
                raise ValueError(
                    "ADMIN_API_KEY is too short for production; use at least 32 "
                    "random characters (python -c \"import secrets; print(secrets.token_urlsafe(32))\")."
                )
        return self


# A single shared settings object. Other files simply do:
#     from app.core.config import settings
settings = Settings()
