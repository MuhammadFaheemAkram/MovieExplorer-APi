#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# How the API starts ON THE SERVER.
# Since Stage 2 this is the Docker image's CMD (see Dockerfile), so it runs
# when the container starts: on Render, or locally with `docker run`.
#
# Locally you use `fastapi dev app/main.py` - it auto-reloads on every file
# save and only listens on your own Mac. A server needs something different.
# ---------------------------------------------------------------------------

# Stop at the first failing command. Without this, a failed migration would
# be ignored and the API would start against the wrong tables.
set -e

# 1) Bring the database tables up to date (Room-migration style).
#    Safe to run on every deploy: Alembic only applies migrations the
#    database hasn't seen yet (it remembers them in the `alembic_version` table).
echo "Running database migrations..."
alembic upgrade head

# 2) Start the web server.
#    --host 0.0.0.0              listen on ALL network interfaces, so Render's
#                                router can reach us. (127.0.0.1 = only this
#                                machine, which nobody outside could call.)
#    --port $PORT                Render decides the port and puts it in the
#                                PORT env variable; default 8000 for local tries.
#    --forwarded-allow-ips "*"   Render's proxy handles HTTPS and forwards plain
#                                HTTP to us with an "X-Forwarded-Proto: https"
#                                header. Trusting it makes FastAPI build correct
#                                https:// URLs (e.g. in redirects).
#    exec                        replace this shell with uvicorn, so Render's
#                                stop signal reaches uvicorn directly and it
#                                can finish open requests before shutting down.
echo "Starting uvicorn on port ${PORT:-8000}..."
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port "${PORT:-8000}" \
    --forwarded-allow-ips "*"
