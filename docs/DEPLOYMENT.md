# 🚀 Deployment: Movie Explorer API on Render + Neon

> **Goal:** put the API on the internet (free) so the Android and iOS apps work from anywhere, not only on your Mac.
>
> **Stack:** **Render** (runs the FastAPI app) + **Neon** (runs PostgreSQL). No Docker yet; that is the next learning step.

---

## 🎯 Phase Goal

Today the app only works like this:

```
Your Mac:  uvicorn (FastAPI) ──► Postgres.app (localhost:5432)
               ▲
Emulator / Simulator (10.0.2.2 / 127.0.0.1)
```

After this phase:

```
Render (Frankfurt): FastAPI ──► Neon (Frankfurt): PostgreSQL
        ▲  https://movie-explorer-api-xxxx.onrender.com
Any phone, anywhere (HTTPS)
```

Two parts:

1. **Make the code production-ready** (done in this phase, see below).
2. **Create the accounts and deploy** (you do it, step by step, in [Deploy it: step by step](#-deploy-it-step-by-step)).

---

## ✅ What Was Implemented

| Change | File | Why |
|---|---|---|
| `ADMIN_API_KEY` + `require_admin_key` dependency | `app/core/config.py`, `app/api/deps.py` | Once public, strangers could delete movies. Create/edit/delete now need the `X-API-Key` header |
| Movie write endpoints protected | `app/api/routes/movies.py` | `dependencies=[AdminKeyRequired]` on POST / PATCH / DELETE |
| The app refuses to start without a key (32+ chars), **everywhere** | `app/core/config.py` | Fail loudly at startup instead of running unprotected |
| Database URL fix (`postgresql://` → `postgresql+psycopg://`) | `app/core/config.py` | Paste Neon's URL exactly as shown; SQLAlchemy still uses psycopg 3 |
| Secrets hidden in settings errors | `app/core/config.py` (`hide_input_in_errors`) | A bad setting must not print your DB password into server logs |
| Production start script | `scripts/start_production.sh` | Migrations, then uvicorn on `0.0.0.0:$PORT` behind Render's proxy |
| Render Blueprint | `render.yaml` | The server setup is a file in git ("Infrastructure as Code") |
| 13 new tests | `tests/test_deployment.py` | Key required/wrong/empty/correct, reads + favorites stay public, startup checks, URL fix |

**What did NOT change:** reading movies and favorites stays public (no key).

**What DID change for local work:** your `.env` needs an `ADMIN_API_KEY` too (use a different one than Render's), and the Android/iOS apps must send it for create/edit/delete, also against your Mac.

### 🐞 Fix of 2026-12-06: "the server accepted writes without a key"
The first version only demanded the key when `ENVIRONMENT=production` was set, and stayed **open** otherwise (to make local work easy). The deployed service had `DEBUG=false` but no `ENVIRONMENT`, so it started in "development" mode and anyone could create movies.

**The lesson ("fail closed"):** a safety check must not depend on remembering an *extra* setting. If something is missing, the safe outcome is "refuse", not "allow". Now there is no development exception at all: no key → the app does not start, on the Mac or on Render. The test `test_debug_false_alone_does_not_skip_the_check` locks this in.

---

## 🧠 Backend Concepts Demonstrated

### 1. Configuration through environment variables ("12-factor app")
The code never contains secrets or server addresses. It reads them from **environment variables**:

- On your Mac they come from `.env` (git-ignored).
- On Render there is **no `.env` file**. You type the values into the dashboard (or `render.yaml` declares them), and Render injects them as environment variables.
- A real environment variable **wins** over the same key in `.env`. That's why `DATABASE_URL='...' python -m scripts.seed_movies` talks to Neon even though `.env` says localhost.

**Android analogy:** `BuildConfig` fields per build type, with the secrets kept in `local.properties` and never committed.

### 2. Fail fast on bad configuration
`check_admin_api_key()` runs once when the app starts. No admin key (or a short one) → the app **crashes at startup** with a clear message. A crash during deploy is visible and safe (Render keeps the old version running). An unprotected API that runs silently is not.

### 3. Protecting endpoints with a dependency
```python
@router.delete("/{movie_id}", dependencies=[AdminKeyRequired])
```
FastAPI runs `require_admin_key()` before the endpoint. If it raises `HTTPException(401)`, the endpoint never runs. One function guards many endpoints, like an OkHttp interceptor (but on the server).

`secrets.compare_digest` compares in **constant time**. A normal `==` returns as soon as one character differs, so an attacker could time the responses and guess the key one character at a time.

> **Honest limit:** an API key is shared by everyone who has it, and it identifies an **app**, not a **person**. It's the right tool for a single-admin demo. Real multi-user permissions need login (JWT) + roles, like SpendWise and Evently already have.

### 4. `0.0.0.0` vs `127.0.0.1`
`127.0.0.1` means "accept connections from this machine only". On a server, requests come from Render's router (another machine), so uvicorn must listen on `0.0.0.0` (all interfaces). The **port** is chosen by Render and passed in `$PORT`.

### 5. Reverse proxy and HTTPS termination
```
Phone ──HTTPS──► Render proxy (has the certificate) ──HTTP──► uvicorn
```
Your code never handles certificates. The proxy adds `X-Forwarded-Proto: https`, and `--forwarded-allow-ips "*"` tells uvicorn to trust it, so FastAPI knows the original request was HTTPS (important for redirect URLs).

### 6. Migrations on every deploy
The start script runs `alembic upgrade head` **before** starting the server. It's safe to run every time, because Alembic applies only the migrations the database hasn't seen yet. Same idea as Room running `Migration(1, 2)` when the app starts.

### 7. Health checks and zero-downtime deploys
On each deploy Render starts the **new** version, calls `GET /health`, and switches traffic only when it answers 200. If the new version crashes (bad config, failed migration), users keep getting the old version.

### 8. Managed database: direct vs pooled connection
Neon offers two URLs:

| URL | Host looks like | Use it when |
|---|---|---|
| **Direct** ✅ | `ep-xxx.eu-central-1.aws.neon.tech` | A long-running server with its own pool (**us**: SQLAlchemy pool 20 + 20) |
| Pooled | `ep-xxx-pooler.eu-central-1.aws.neon.tech` | Serverless functions that open lots of short connections (Vercel, Lambda) |

We already have a connection pool in the app (see `app/core/database.py`). Neon's direct connection allows ~100 connections even on the free plan, so our 40 fit. We keep 20 + 20 because shrinking the pool below FastAPI's 40 worker threads brings back the deadlock we fixed on 2026-11-17.

### 9. Cold starts (the price of "free")
- **Render free** puts the API to sleep after **15 minutes** without requests. The next request wakes it up, which takes about **30–60 seconds**.
- **Neon free** suspends the database after **5 minutes** idle. Waking it takes about a second, and `pool_pre_ping=True` quietly replaces dead connections.

So the **first request after a break is slow**. The mobile apps need longer timeouts (next phase). A paid instance (~$7/month) never sleeps.

---

## 🔄 Data Flow (one deploy)

```
git push origin main
   │
   ▼
Render sees the new commit (autoDeploy: true)
   │
   ├─ buildCommand:  pip install -r requirements.txt      (Python 3.15.0)
   │
   ├─ startCommand:  bash scripts/start_production.sh
   │      ├─ alembic upgrade head      ──► Neon (creates/updates tables)
   │      └─ uvicorn on 0.0.0.0:$PORT
   │
   ├─ GET /health  → {"status":"ok","database":"ok"} ?
   │      yes → switch traffic to the new version
   │      no  → keep the old version, mark the deploy failed (see Logs)
   ▼
https://movie-explorer-api-xxxx.onrender.com is live
```

---

## 🛠 Deploy it: step by step

You create the accounts yourself. Both have free plans and need no credit card.

### Step 1: Create the database on Neon
1. Go to **https://neon.com**, then **Sign up** (signing in with GitHub is easiest).
2. **Create project:**
   - Name: `movie-explorer`
   - Postgres version: the newest offered (your Mac runs 18)
   - Region: **AWS Europe Central 1 (Frankfurt)**, the same region as Render in `render.yaml`. The API and the database should be close to each other: every query crosses that distance.
3. On the project dashboard, click **Connect**:
   - Turn **Connection pooling OFF** (we want the **direct** URL, without `-pooler`).
   - Copy the connection string. It looks like
     `postgresql://neondb_owner:xxxxx@ep-xxx.eu-central-1.aws.neon.tech/neondb?sslmode=require`
   - Keep it secret. **Never commit it.** You can paste it as is: the app adds `+psycopg` for you.

> `sslmode=require` = the connection is encrypted. Cloud databases are reachable from the internet, so they insist on it. Postgres.app on your Mac doesn't need it.

### Step 2: Push the code to GitHub
Render deploys from GitHub. After this phase is committed:
```bash
git push origin main
```

### Step 3: Create the service on Render (from `render.yaml`)
1. Go to **https://render.com**, then **Get Started** (sign in with GitHub).
2. Give Render access to the **MovieExplorer-APi** repository (it's private, so you pick it in the GitHub permission screen).
3. **New + → Blueprint**, then pick the repo. Render reads `render.yaml` and shows one web service, `movie-explorer-api`.
4. It asks for **`DATABASE_URL`** (marked `sync: false`). Paste the Neon **direct** URL.
5. **Apply.** Watch the **Logs** tab. You should see, in order:
   - `pip install ...` (build)
   - `Running database migrations...` then Alembic lines
   - `Uvicorn running on http://0.0.0.0:10000`
   - `GET /health 200` (Render's health check)
6. Your URL is at the top of the service page, e.g. `https://movie-explorer-api-xxxx.onrender.com`.

### Step 4: Fill the cloud database with the sample movies
The new database has tables (migrations ran) but no rows. Run the **same seed script** from your Mac, pointed at Neon:
```bash
DATABASE_URL='paste-the-neon-url-here' .venv/bin/python -m scripts.seed_movies
```
Single quotes matter: the URL contains `?` and `&`, which the shell would otherwise interpret. The real environment variable overrides `.env`, so only this one command talks to Neon.

> Start the command with a space (` DATABASE_URL=...`) and zsh (with `HIST_IGNORE_SPACE` on) won't save the password in your shell history.

### Step 5: Check it works
Replace the URL with yours:
```bash
curl https://movie-explorer-api-xxxx.onrender.com/health
```
```bash
curl "https://movie-explorer-api-xxxx.onrender.com/api/v1/movies?limit=2"
```
```bash
curl -i -X DELETE https://movie-explorer-api-xxxx.onrender.com/api/v1/movies/1
```
Expected: `{"status":"ok","database":"ok"}`, then 2 movies, then **401** `Missing X-API-Key header.` (good: strangers can't delete).

Swagger works too: `https://…onrender.com/docs`.

### Step 6: Find your admin key
Render → `movie-explorer-api` → **Environment** → `ADMIN_API_KEY` → reveal. This is what the apps (and you, in Swagger's `X-API-Key` field) send for create/edit/delete. To rotate it: edit the value there and Render restarts the service.

---

## 🧯 Troubleshooting

| Symptom (Render logs / curl) | Cause | Fix |
|---|---|---|
| Build fails while installing Python 3.15.0 | Render doesn't have that exact version | Set `PYTHON_VERSION` to the newest 3.14.x in the Environment tab (the code doesn't need 3.15). Docker removes this problem completely |
| `ADMIN_API_KEY is not set` / `too short` | Key missing or < 32 chars | Environment tab (or local `.env`) → set `ADMIN_API_KEY` (32+ random chars) |
| Writes work without a key | An old deploy (before the 2026-12-06 fix) is still running | Check the latest commit is deployed (Render → Events), and that `ADMIN_API_KEY` is set |
| `Field required … database_url` | `DATABASE_URL` not set | Environment tab → paste the Neon URL |
| `connection ... failed` / `SSL` errors | Wrong URL, or `sslmode=require` missing | Copy the URL again from Neon → Connect |
| `/health` → `"database":"unavailable"` | API runs, DB unreachable | Check the Neon project isn't deleted or paused, and that the URL is right |
| First request takes ~50 s or times out | Render free instance was asleep (cold start) | Expected. Retry, or raise the app's timeout |
| `prepared statement ... does not exist` | You used the **pooled** (`-pooler`) URL | Use the direct URL |
| Seed script writes to localhost instead of Neon | `DATABASE_URL=` typed without quotes / on a separate line | Put it on the **same line** as the command, in single quotes |

---

## 📂 Important Files

| File | Role |
|---|---|
| `render.yaml` | Server definition: runtime, region, plan, build/start commands, health check, env vars |
| `scripts/start_production.sh` | Production start: `set -e`, migrations, `exec uvicorn` on `0.0.0.0:$PORT` |
| `app/core/config.py` | `admin_api_key` (always required), URL fix, startup checks |
| `app/api/deps.py` | `require_admin_key()` |
| `app/api/routes/movies.py` | `AdminKeyRequired` on POST / PATCH / DELETE |
| `tests/test_deployment.py` | Tests for all of the above |
| `.env.example` | Documents `ADMIN_API_KEY` |

## 🧩 Important Classes / Functions

- **`Settings.use_psycopg_driver`**: a `@field_validator` that rewrites the URL prefix before it's stored.
- **`Settings.check_admin_api_key`**: a `@model_validator(mode="after")` that runs once after all settings are loaded and stops the app if the key is missing or shorter than 32 characters.
- **`require_admin_key`**: a FastAPI dependency that reads the `X-API-Key` header with `Header()` and raises 401.
- **`AdminKeyRequired = Depends(require_admin_key)`**: used in `dependencies=[...]` because we need the check, not a return value.

---

## 🎤 Interview Notes

- **"How do you manage config and secrets?"** Environment variables (12-factor). `.env` locally and git-ignored; the hosting provider's secret store in production; validated at startup with pydantic-settings; secrets hidden from error output.
- **"Why `0.0.0.0`?"** `127.0.0.1` accepts loopback only. In a container or on a server the traffic arrives from another interface.
- **"Where do migrations run?"** In the start/release step, before the new version takes traffic. They're idempotent (Alembic tracks the applied revisions). With several instances you'd move them to a single pre-deploy job so two instances don't migrate at once.
- **"How do you avoid downtime on deploy?"** A health check gates the traffic switch, and the old version keeps serving until the new one is healthy.
- **"API key vs JWT?"** An API key identifies a client/app, is long-lived and shared. A JWT identifies a user, is short-lived and carries claims and roles. Use API keys for server-to-server or single-admin tools, and JWT for users.
- **"Why `compare_digest`?"** Constant-time comparison prevents timing attacks.
- **"Pooled vs direct DB connection?"** A long-running server with its own pool → direct. Serverless with many short-lived connections → an external pooler (PgBouncer).
- **"Free tier trade-offs?"** Cold starts (sleeping instances), DB auto-suspend, no backups, small RAM.

## 📋 Learning Checklist

- [ ] I can explain why the server has no `.env` file and where its settings come from.
- [ ] I can explain `0.0.0.0` vs `127.0.0.1`, and what `$PORT` is.
- [ ] I know what happens, in order, when I `git push` (build → start → migrate → health check → switch).
- [ ] I can find the logs on Render and read a failed deploy.
- [ ] I know why we use Neon's **direct** URL and keep the pool at 20 + 20.
- [ ] I can call a protected endpoint with `X-API-Key` (curl and Swagger).
- [ ] I can explain why the first request after a break is slow, and what it would cost to avoid it.

## 🔮 Future Improvements

1. **Apps → production URL** (next phase): Android `release` build type + iOS Release config point at the Render URL, send `X-API-Key` for admin actions, longer timeouts for cold starts. No more cleartext HTTP needed in production (it's HTTPS).
2. **Docker** (Stage 2): a `Dockerfile` for this same app, deployed on Render as a Docker service. It pins the OS and Python exactly and runs the same everywhere (Cloud Run, a VPS, AWS, ...).
3. **CI**: GitHub Actions runs `pytest` on every push, so a broken commit never deploys.
4. **Separate dev dependencies**: `requirements-dev.txt` for pytest, so the server doesn't install test tools.
5. **Backups**: Neon free keeps a short history (point-in-time restore). For real data, consider a paid plan or a scheduled `pg_dump`.
6. **User accounts (JWT)**: per-user favorites, and a real admin role instead of a shared key.
7. **Custom domain**, e.g. `api.bitfuse.co`: Render supports it for free (you need to own the domain).
