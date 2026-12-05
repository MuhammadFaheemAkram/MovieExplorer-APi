"""
FastAPI dependencies ("dependency injection").

A dependency is a function FastAPI calls FOR you before running an endpoint.
Its return value is passed into the endpoint as a parameter.

Chain for every request:
    get_db()  ->  Session  ->  get_movie_service(db)  ->  MovieService(db)  ->  endpoint

Android analogy: Hilt modules (`@Provides fun provideMovieRepository(...)`).

`Annotated[MovieService, Depends(get_movie_service)]` means:
    "the type is MovieService, and FastAPI should build it by calling
     get_movie_service()". Giving it a short name (MovieServiceDep) keeps
     endpoint signatures readable.
"""

import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.services import FavoriteService, MovieService

# "A SQLAlchemy Session, created by get_db()".
DbSession = Annotated[Session, Depends(get_db)]


def get_movie_service(db: DbSession) -> MovieService:
    return MovieService(db)


def get_favorite_service(db: DbSession) -> FavoriteService:
    return FavoriteService(db)


MovieServiceDep = Annotated[MovieService, Depends(get_movie_service)]
FavoriteServiceDep = Annotated[FavoriteService, Depends(get_favorite_service)]


# ---------------------------------------------------------------------------
# Admin API key (protects create / edit / delete once the API is public)
# ---------------------------------------------------------------------------
def require_admin_key(
    # Header(...) = FastAPI reads this value from the HTTP header "X-API-Key".
    # (A Python name can't contain "-", so FastAPI converts x_api_key ->
    # "x-api-key". Header names are case-insensitive.)
    x_api_key: Annotated[str | None, Header(description="Admin key for write endpoints.")] = None,
) -> None:
    """
    Allow the request only if it carries the correct admin key.

    How it's used: the movie write endpoints list it in `dependencies=[...]`,
    so FastAPI runs this check BEFORE the endpoint. If it raises, the endpoint
    never runs and the client gets 401.

    Android analogy: an OkHttp Interceptor on the SERVER side - one place
    that guards many endpoints, instead of an if-check in each one.
    """
    expected_key = settings.admin_api_key

    # No key configured (your Mac, ENVIRONMENT=development) -> writes stay open.
    # Production can't get here without a key: config.py refuses to start.
    if not expected_key:
        return

    if x_api_key is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header.",
        )

    # secrets.compare_digest instead of `==`:
    # `==` stops at the FIRST different character, so an attacker could measure
    # tiny time differences and guess the key letter by letter ("timing attack").
    # compare_digest always takes the same time.
    # .encode() turns both into bytes: compare_digest only accepts plain-ASCII
    # *strings*, and a client could send any characters in a header.
    if not secrets.compare_digest(x_api_key.encode(), expected_key.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key.",
        )
