#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# How the API starts ON THE SERVER.
# Since Stage 2 this is the Docker image's CMD (see Dockerfile), so it runs
# when the container starts: on Render, or locally with `docker run`.
#
# Also used by AWS EC2 (deploy/ec2/movieexplorer-api.service). There the unit
# sets RUN_MIGRATIONS=false (deploy.sh migrates once, before the restart),
# HOST=127.0.0.1 (only Nginx on the same machine may talk to us), PORT=8001
# and ROOT_PATH=/movieexplorer (Nginx serves us under that path). Docker and
# Render set none of these, so nothing changes for them.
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
if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    echo "Running database migrations..."
    alembic upgrade head
fi

# 2) Start the web server.
#    --host $HOST                default 0.0.0.0 = listen on ALL network
#                                interfaces, so Render's router can reach us.
#                                EC2 uses 127.0.0.1 (only this machine): Nginx
#                                is in front.
#    --port $PORT                Render decides the port and puts it in the
#                                PORT env variable; default 8000 for local tries.
#    --root-path $ROOT_PATH      the path prefix a proxy serves us under. EC2:
#                                "/movieexplorer". Empty everywhere else.
#    --forwarded-allow-ips "*"   Render's proxy handles HTTPS and forwards plain
#                                HTTP to us with an "X-Forwarded-Proto: https"
#                                header. Trusting it makes FastAPI build correct
#                                https:// URLs (e.g. in redirects).
#    exec                        replace this shell with uvicorn, so Render's
#                                stop signal reaches uvicorn directly and it
#                                can finish open requests before shutting down.
echo "Starting uvicorn on ${HOST:-0.0.0.0}:${PORT:-8000}${ROOT_PATH:+ (root path $ROOT_PATH)}..."
exec uvicorn app.main:app \
    --host "${HOST:-0.0.0.0}" \
    --port "${PORT:-8000}" \
    --root-path "${ROOT_PATH:-}" \
    --forwarded-allow-ips "*"
