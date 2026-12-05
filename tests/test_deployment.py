"""
Tests for the deployment-readiness changes:

1. The admin API key that protects create / edit / delete.
2. The production safety checks and the database-URL fix in Settings.

`monkeypatch` is a built-in pytest fixture that changes something for ONE test
and automatically puts it back afterwards (like Mockito's `when(...)` scoped
to a single test). We use it to pretend ADMIN_API_KEY is set.
"""

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings

# 32+ characters, like a real production key (but obviously not a real one).
TEST_KEY = "test-admin-key-0123456789abcdefghij"

NEW_MOVIE = {
    "title": "Protected Movie",
    "overview": "Only the admin may create me.",
    "posterUrl": "https://picsum.photos/seed/p/500/750",
    "backdropUrl": "https://picsum.photos/seed/q/1200/675",
    "rating": 7.0,
    "releaseYear": 2026,
    "genres": ["Drama"],
}


@pytest.fixture
def admin_key_enabled(monkeypatch):
    """Turn the admin key ON for one test (the shared settings object is patched)."""
    monkeypatch.setattr(settings, "admin_api_key", TEST_KEY)


# ---------------------------------------------------------------------------
# 1. Admin API key
# ---------------------------------------------------------------------------
def test_create_without_key_is_rejected(client, admin_key_enabled):
    response = client.post("/api/v1/movies", json=NEW_MOVIE)

    assert response.status_code == 401
    assert response.json() == {"detail": "Missing X-API-Key header."}


def test_create_with_wrong_key_is_rejected(client, admin_key_enabled):
    response = client.post("/api/v1/movies", json=NEW_MOVIE, headers={"X-API-Key": "wrong"})

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid API key."}


def test_create_with_correct_key_works(client, admin_key_enabled):
    response = client.post("/api/v1/movies", json=NEW_MOVIE, headers={"X-API-Key": TEST_KEY})

    assert response.status_code == 201
    assert response.json()["title"] == "Protected Movie"


def test_non_ascii_key_is_rejected_not_crashing(client, admin_key_enabled):
    # Headers travel as raw bytes. We send "café" as latin-1 bytes (a str header
    # would be refused by the test client itself); the server decodes it into
    # a str with a non-ASCII "é", which secrets.compare_digest can't take
    # directly - deps.py compares bytes, so this is a clean 401, not a 500.
    response = client.post(
        "/api/v1/movies",
        json=NEW_MOVIE,
        headers={"X-API-Key": "café".encode("latin-1")},
    )

    assert response.status_code == 401


def test_update_and_delete_need_the_key(client, make_movie, monkeypatch):
    # Create the movie while the key is still OFF (make_movie sends no header).
    movie = make_movie()
    monkeypatch.setattr(settings, "admin_api_key", TEST_KEY)
    url = f"/api/v1/movies/{movie['id']}"

    assert client.patch(url, json={"rating": 9.0}).status_code == 401
    assert client.delete(url).status_code == 401

    # Same calls WITH the key succeed.
    headers = {"X-API-Key": TEST_KEY}
    assert client.patch(url, json={"rating": 9.0}, headers=headers).status_code == 200
    assert client.delete(url, headers=headers).status_code == 204


def test_reading_and_favorites_stay_public(client, make_movie, monkeypatch):
    movie = make_movie()
    monkeypatch.setattr(settings, "admin_api_key", TEST_KEY)

    # No X-API-Key header on any of these.
    assert client.get("/api/v1/movies").status_code == 200
    assert client.get(f"/api/v1/movies/{movie['id']}").status_code == 200
    assert client.put(f"/api/v1/favorites/{movie['id']}").status_code == 200
    assert client.get("/api/v1/favorites").status_code == 200
    assert client.delete(f"/api/v1/favorites/{movie['id']}").status_code == 204
    assert client.get("/health").status_code == 200


def test_writes_are_open_when_no_key_is_configured(client, monkeypatch):
    # Your Mac: ADMIN_API_KEY empty -> no header needed (local development).
    monkeypatch.setattr(settings, "admin_api_key", None)

    response = client.post("/api/v1/movies", json=NEW_MOVIE)

    assert response.status_code == 201


# ---------------------------------------------------------------------------
# 2. Settings: production checks + database URL fix
# ---------------------------------------------------------------------------
# `_env_file=None` = ignore the .env file, so ONLY the values given here count.
LOCAL_URL = "postgresql+psycopg://user:pass@localhost:5432/db"


def test_production_without_admin_key_refuses_to_start():
    with pytest.raises(ValidationError, match="ADMIN_API_KEY must be set"):
        Settings(_env_file=None, database_url=LOCAL_URL, environment="production", admin_api_key=None)


def test_production_with_short_admin_key_refuses_to_start():
    with pytest.raises(ValidationError, match="too short"):
        Settings(_env_file=None, database_url=LOCAL_URL, environment="production", admin_api_key="short")


def test_production_with_long_admin_key_is_fine():
    production = Settings(
        _env_file=None,
        database_url=LOCAL_URL,
        environment="production",
        admin_api_key=TEST_KEY,
    )

    assert production.environment == "production"


def test_unknown_environment_name_is_rejected():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=LOCAL_URL, environment="prod")


@pytest.mark.parametrize(
    "pasted_url",
    [
        "postgresql://user:pass@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require",
        "postgres://user:pass@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require",
    ],
)
def test_cloud_database_url_gets_the_psycopg_driver(pasted_url):
    # Paste the URL exactly as Neon/Render shows it -> the driver is added for us.
    cloud = Settings(_env_file=None, database_url=pasted_url)

    expected = "postgresql+psycopg://user:pass@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require"
    assert cloud.database_url == expected


def test_local_database_url_is_unchanged():
    local = Settings(_env_file=None, database_url=LOCAL_URL)

    assert local.database_url == LOCAL_URL
