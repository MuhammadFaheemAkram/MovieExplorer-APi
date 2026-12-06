# ---------------------------------------------------------------------------
# Dockerfile = the RECIPE for an image.
#
#   Dockerfile  --docker build-->  image  --docker run-->  container
#   (recipe)                       (packaged app:          (a running copy
#                                   OS + Python + code)     of the image)
#
# Android analogy: Dockerfile ≈ build.gradle, image ≈ a signed APK,
# container ≈ the app running on a phone. Build the image ONCE and it runs the
# same on your Mac, on Render, on Google Cloud Run, on a VPS...
#
# Each instruction below creates a LAYER. Docker caches layers and reuses a
# layer as long as nothing it depends on changed. That's why the ORDER matters:
# things that rarely change (Python, dependencies) come first, our code
# (changes every commit) comes last.
#
# Build and run locally: see docs/DOCKER.md.
# ---------------------------------------------------------------------------

# 1) Base image: Debian Linux (slim = without compilers, docs, ...) with
#    Python 3.15 already installed. "3.15" (not "3.15.2") means a rebuild picks
#    up Python's security patch releases automatically, but never jumps to 3.16.
FROM python:3.15-slim

# 2) Settings for Python inside the container.
#    PYTHONDONTWRITEBYTECODE=1  don't write .pyc files (they'd be thrown away
#                               with the container anyway).
#    PYTHONUNBUFFERED=1         print logs IMMEDIATELY. Without it Python keeps
#                               output in a buffer and Render's log view would
#                               show nothing (or lose the last lines on a crash).
#    PIP_NO_CACHE_DIR=1         pip keeps no download cache -> smaller image.
#    PIP_DISABLE_PIP_VERSION_CHECK=1  no "a new pip is available" noise.
#    PIP_ROOT_USER_ACTION=ignore  pip warns about installing as root. On your
#                               Mac that warning matters (use a venv!); here
#                               the container IS the isolated environment, so
#                               a venv inside it would add nothing.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

# 3) A normal (non-root) user to run the app.
#    By default a container runs as root. If someone ever found a bug that let
#    them run code in our API, root would let them do much more damage.
#    Android analogy: every app runs as its own unprivileged Linux user.
RUN useradd --create-home --uid 10001 appuser

# 4) All following commands run inside /app (created automatically).
WORKDIR /app

# 5) Install dependencies FIRST, with ONLY requirements.txt copied in.
#    Docker caches this layer: as long as requirements.txt is unchanged, a
#    rebuild skips the slow `pip install` completely, even if you changed code.
#    (requirements.txt = runtime only; pytest is in requirements-dev.txt.)
COPY requirements.txt .
RUN pip install -r requirements.txt

# 6) Now copy our code. .dockerignore keeps out .env (secrets!), .venv, .git,
#    tests and other things the server doesn't need.
#    The files stay owned by root, so `appuser` can read but NOT change them.
COPY . .

# 7) From here on (and when the container runs) we are `appuser`, not root.
USER appuser

# 8) Documentation only: "this app listens on port 8000". It doesn't open
#    anything by itself; `docker run -p 8000:8000` does. On Render the PORT
#    env variable decides the real port (see scripts/start_production.sh).
EXPOSE 8000

# 9) Docker's own health check (shown by `docker ps` as healthy/unhealthy).
#    The slim image has no curl, so we use Python's built-in urllib.
#    Render ignores this and uses healthCheckPath from render.yaml instead,
#    but it's handy locally and on other hosts.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=4)"

# 10) What runs when the container starts: the SAME script as the non-Docker
#     deploy (migrations, then uvicorn on 0.0.0.0:$PORT). Secrets such as
#     DATABASE_URL and ADMIN_API_KEY are NOT in the image; they are given
#     when the container starts (`docker run -e ...` / Render's Environment).
#     JSON ("exec") form: no extra shell in between, so stop signals reach
#     the script (which then `exec`s uvicorn).
CMD ["bash", "scripts/start_production.sh"]
