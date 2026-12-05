"""
Tests for the deployment-readiness changes:

1. The admin API key that protects create / edit / delete.
2. The startup checks and the database-URL fix in Settings.

Two clients (see tests/conftest.py):
    client            -> the ADMIN: sends the X-API-Key header from .env
    anonymous_client  -> a stranger: sends no key at all
"""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

NEW_MOVIE = {
    "title": "Protected Movie",
    "overview": "Only the admin may create me.",
    "posterUrl": "https://picsum.photos/seed/p/500/750",
    "backdropUrl": "https://picsum.photos/seed/q/1200/675",
    "rating": 7.0,
    "releaseYear": 2026,
    "genres": ["Drama"],
}


# ---------------------------------------------------------------------------
# 1. Admin API key
# ---------------------------------------------------------------------------
def test_create_without_key_is_rejected(anonymous_client):
    response = anonymous_client.post("/api/v1/movies", json=NEW_MOVIE)

    assert response.status_code == 401
    assert response.json() == {"detail": "Missing X-API-Key header."}


def test_create_with_wrong_key_is_rejected(anonymous_client):
    response = anonymous_client.post("/api/v1/movies", json=NEW_MOVIE, headers={"X-API-Key": "wrong"})

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid API key."}


def test_create_with_empty_key_is_rejected(anonymous_client):
    # An empty header must never match anything.
    response = anonymous_client.post("/api/v1/movies", json=NEW_MOVIE, headers={"X-API-Key": ""})

    assert response.status_code == 401


def test_create_with_correct_key_works(client):
    response = client.post("/api/v1/movies", json=NEW_MOVIE)

    assert response.status_code == 201
    assert response.json()["title"] == "Protected Movie"


def test_non_ascii_key_is_rejected_not_crashing(anonymous_client):
    # Headers travel as raw bytes. We send "café" as latin-1 bytes (a str header
    # would be refused by the test client itself); the server decodes it into
    # a str with a non-ASCII "é", which secrets.compare_digest can't take
    # directly - deps.py compares bytes, so this is a clean 401, not a 500.
    response = anonymous_client.post(
        "/api/v1/movies",
        json=NEW_MOVIE,
        headers={"X-API-Key": "café".encode("latin-1")},
    )

    assert response.status_code == 401


def test_update_and_delete_need_the_key(anonymous_client, make_movie):
    movie = make_movie()  # created by the admin `client`
    url = f"/api/v1/movies/{movie['id']}"

    # A stranger can't change or delete it...
    assert anonymous_client.patch(url, json={"rating": 9.0}).status_code == 401
    assert anonymous_client.delete(url).status_code == 401

    # ...and the movie is untouched.
    still_there = anonymous_client.get(url)
    assert still_there.status_code == 200
    assert still_there.json()["rating"] == movie["rating"]


def test_reading_and_favorites_stay_public(anonymous_client, make_movie):
    movie = make_movie()

    # No X-API-Key header on any of these.
    assert anonymous_client.get("/api/v1/movies").status_code == 200
    assert anonymous_client.get(f"/api/v1/movies/{movie['id']}").status_code == 200
    assert anonymous_client.put(f"/api/v1/favorites/{movie['id']}").status_code == 200
    assert anonymous_client.get("/api/v1/favorites").status_code == 200
    assert anonymous_client.delete(f"/api/v1/favorites/{movie['id']}").status_code == 204
    assert anonymous_client.get("/health").status_code == 200


# ---------------------------------------------------------------------------
# 2. Settings: the key is ALWAYS required + database URL fix
# ---------------------------------------------------------------------------
# `_env_file=None` = ignore the .env file, so ONLY the values given here count.
LOCAL_URL = "postgresql+psycopg://user:pass@localhost:5432/db"
GOOD_KEY = "test-admin-key-0123456789abcdefghij"  # 32+ characters


def test_missing_admin_key_refuses_to_start():
    # No "development mode" escape hatch: no key -> no app, anywhere.
    with pytest.raises(ValidationError, match="ADMIN_API_KEY is not set"):
        Settings(_env_file=None, database_url=LOCAL_URL)


def test_short_admin_key_refuses_to_start():
    with pytest.raises(ValidationError, match="too short"):
        Settings(_env_file=None, database_url=LOCAL_URL, admin_api_key="short")


def test_debug_false_alone_does_not_skip_the_check():
    # The production bug of 2026-12-06: DEBUG=false (and no key) used to start
    # an API with OPEN writes. Now the key is required no matter what.
    with pytest.raises(ValidationError, match="ADMIN_API_KEY is not set"):
        Settings(_env_file=None, database_url=LOCAL_URL, debug=False)


def test_long_admin_key_is_fine():
    configured = Settings(_env_file=None, database_url=LOCAL_URL, admin_api_key=GOOD_KEY)

    assert configured.admin_api_key == GOOD_KEY


@pytest.mark.parametrize(
    "pasted_url",
    [
        "postgresql://user:pass@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require",
        "postgres://user:pass@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require",
    ],
)
def test_cloud_database_url_gets_the_psycopg_driver(pasted_url):
    # Paste the URL exactly as Neon/Render shows it -> the driver is added for us.
    cloud = Settings(_env_file=None, database_url=pasted_url, admin_api_key=GOOD_KEY)

    expected = "postgresql+psycopg://user:pass@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require"
    assert cloud.database_url == expected


def test_local_database_url_is_unchanged():
    local = Settings(_env_file=None, database_url=LOCAL_URL, admin_api_key=GOOD_KEY)

    assert local.database_url == LOCAL_URL
