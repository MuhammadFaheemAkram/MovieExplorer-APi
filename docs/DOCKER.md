# 🐳 Stage 2: Movie Explorer API as a Docker image

> Stage 1 ([DEPLOYMENT.md](DEPLOYMENT.md)): Render installed Python and ran our commands.
> **Stage 2 (this doc): we ship a Docker image, and Render just runs it.**
> Stage 3 (later): Docker Compose, which starts the API + PostgreSQL locally with one command.

---

## 🎯 Phase Goal

Package the API **once** as a Docker image that contains everything it needs (Linux, Python 3.15, the pinned packages, our code) and deploy **that image** to Render. The database stays on Neon, and the URL, env vars and behaviour stay the same.

Why bother if Stage 1 already works?

- **"Works on my machine" is gone.** The image is the machine. Your Mac, Render, Google Cloud Run, AWS or a $5 VPS all run the identical box.
- **No more waiting for the host to support a version.** Stage 1 needed Render to support Python 3.15.0 exactly. Now the Python version is set by one line in the `Dockerfile`.
- **Portable deploys.** Moving to another host means "run this image there", not "re-learn their build system".
- **It's the industry default.** Almost every backend team ships containers, so job interviews assume you know them.

---

## ✅ What Was Implemented

| File | What it does |
|---|---|
| `Dockerfile` | The recipe: `python:3.15-slim` base image, install `requirements.txt`, copy the code, switch to a non-root user, start with `scripts/start_production.sh` |
| `.dockerignore` | Keeps `.env` (secrets), `.venv`, `.git`, `tests/`, `docs/` out of the image |
| `requirements-dev.txt` (new) | `requirements.txt` + pytest. You install this on your Mac. The image only installs `requirements.txt` |
| `render.yaml` | `runtime: python` changed to `runtime: docker`. `buildCommand`, `startCommand` and `PYTHON_VERSION` are gone; the Dockerfile covers all three |
| `scripts/start_production.sh` | Unchanged logic (migrate, then uvicorn). It's now the image's `CMD` |

Verified locally (with Colima, on Apple Silicon):

- `docker build` works. The image is about 413 MB, runs as `appuser`, and contains **no `.env`**.
- Without `ADMIN_API_KEY` the container refuses to start (same fail-closed check as Stage 1).
- With the key: the migrations run, uvicorn runs as **PID 1**, `/health` gives 200, and `docker ps` reports `healthy`.
- The seed script works inside the container (16 movies). `GET` gives 200, `POST` without a key or with a wrong key gives 401, and `POST` with the key gives 201.
- `docker stop` shuts down gracefully in under 0.5 s ("Application shutdown complete").

---

## 🧠 Backend Concepts Demonstrated

### 1. Image vs container (and the Android mental map)

| Docker | Android analogy | In this project |
|---|---|---|
| `Dockerfile` | `build.gradle` | `Dockerfile` |
| **image** (read-only, versioned) | signed APK / AAB | `movie-explorer-api:local` |
| **container** (a running copy) | the app process on a phone | `docker run ...` |
| registry (Docker Hub, GHCR) | Play Store | Render keeps its own; we don't push anywhere yet |
| base image (`FROM`) | `minSdk` + the platform you build on | `python:3.15-slim` (Debian + Python) |

One image can run as many containers as you like, just as one APK installs on many phones.

### 2. Layers and the build cache (why the order in the Dockerfile matters)

Each instruction creates a **layer**. Docker reuses a cached layer until something it depends on changes, and then rebuilds that layer **and every layer after it**.

```
FROM python:3.15-slim        ← almost never changes
ENV ... / useradd            ← almost never changes
COPY requirements.txt        ← changes when you add a package
RUN pip install ...          ← SLOW (~30 s), so cached as long as requirements.txt is unchanged
COPY . .                     ← changes on every commit
```

If `COPY . .` came **before** `pip install`, every code change would reinstall all packages. Gradle works the same way: change one file and it doesn't re-download your dependencies.

### 3. Secrets are given at RUN time, never baked into the image

An image is a file that gets copied, cached and maybe pushed to a registry. Anything inside it should be treated as **public**. So:

- `.dockerignore` excludes `.env`, and we verified it is not in the image.
- `DATABASE_URL` and `ADMIN_API_KEY` come from `docker run -e ...` locally, or from Render's Environment tab in production.
- The same image can then run against your local database, Neon, or anything else: **build once, configure per environment** (the 12-factor idea from Stage 1).

### 4. Run as a non-root user

Containers run as `root` by default. If an attacker ever found a way to run code through our API, root inside the container would let them do far more (and makes escaping the container easier). `USER appuser` takes that away, and the code files stay owned by root, so the app can't even modify itself. This is the same idea as Android giving each app its own unprivileged Linux user.

### 5. PID 1 and graceful shutdown

When Render (or `docker stop`) stops a container, it sends `SIGTERM` to **process 1**. We made uvicorn process 1:

- `CMD ["bash", "scripts/start_production.sh"]` uses the JSON ("exec") form, so no extra `/bin/sh -c` wrapper sits in front.
- The script ends with `exec uvicorn ...`, so bash *replaces itself* with uvicorn.

The logs show `Started server process [1]`, and `docker stop` gives "Waiting for application shutdown... complete": open requests can finish first. If the signal never reached uvicorn, Docker would wait 10 s and then kill it hard (`SIGKILL`), cutting requests off mid-way.

### 6. Ports: inside vs outside the container

A container has its **own network**. Inside it, uvicorn listens on `0.0.0.0:$PORT`. Outside, nothing can reach that port until you **publish** it:

```
-p 8095:10000      your Mac's port 8095  →  container's port 10000
```

`EXPOSE 8000` in the Dockerfile is only documentation. On Render you don't publish ports yourself: Render sets `PORT` and routes HTTPS traffic to it.

### 7. `localhost` inside a container is the container itself

This catches everyone. Your `.env` says `localhost:5432`, but inside the container `localhost` is **the container**, and there's no PostgreSQL in there. That's why the local test runs PostgreSQL in its **own container** on a shared Docker network and connects to it by **container name** (`mx-db:5432`). Docker's built-in DNS turns names into addresses (Compose in Stage 3 does this for you).

### 8. Docker's HEALTHCHECK vs Render's health check

- The Dockerfile's `HEALTHCHECK` lets Docker itself mark the container `healthy`/`unhealthy` (visible in `docker ps`). It's useful locally and on hosts that respect it.
- Render **ignores** it and uses `healthCheckPath: /health` from `render.yaml` to decide whether to switch traffic to a new deploy. Both call the same endpoint.

### 9. CPU architectures: arm64 vs amd64

Your Mac (Apple Silicon) builds **arm64** images, and Render's servers are **amd64** (Intel/AMD). That's fine here because **Render builds the image itself** from the Dockerfile on its own machines. It only matters if you build on your Mac and *push* the image to a registry for a server to pull. Then you'd use `docker buildx build --platform linux/amd64 ...`.

---

## 🔄 Data Flow (one deploy, Stage 2)

```
git push origin main
   │
   ▼
Render sees the new commit (autoDeploy: true)
   │
   ├─ docker build  (render.yaml: runtime docker, dockerfilePath ./Dockerfile)
   │      FROM python:3.15-slim → pip install -r requirements.txt → COPY code → USER appuser
   │
   ├─ docker run  (env vars from Render: DATABASE_URL, ADMIN_API_KEY, DEBUG, PORT)
   │      CMD bash scripts/start_production.sh
   │         ├─ alembic upgrade head   ──► Neon
   │         └─ exec uvicorn 0.0.0.0:$PORT   (PID 1)
   │
   ├─ GET /health → 200?
   │      yes → switch traffic to the new container, stop the old one (SIGTERM → graceful)
   │      no  → keep the old version, mark the deploy failed
   ▼
https://movie-explorer-api-xxxx.onrender.com: same URL, now served from a container
```

---

## 🛠 Step by step

### Step 1: Have Docker running on your Mac

You already have **Colima** (a free, lightweight Docker engine: a small Linux VM with no GUI) and the `docker` command line tool:

```bash
colima start
```

```bash
docker info
```

(Docker Desktop also works; it's Colima with a GUI and different licence terms for companies.) Stop the VM when you're done to free up RAM: `colima stop`.

### Step 2: Build the image

From the project folder:

```bash
docker build -t movie-explorer-api .
```

- `-t movie-explorer-api` = the name (**t**ag) of the image. `:latest` is added automatically.
- `.` = the **build context**: the folder whose files `COPY` can see (minus `.dockerignore`).

Look at the result:

```bash
docker images movie-explorer-api
```

Build again without changing anything: it takes about a second, because every layer comes from the cache. Change a `.py` file and rebuild: only `COPY . .` onward re-runs.

### Step 3: Run it locally (with a throwaway PostgreSQL container)

Create a private network so the two containers can find each other by name:

```bash
docker network create mx-net
```

Start PostgreSQL 18 (test data only, gone when you remove the container):

```bash
docker run -d --name mx-db --network mx-net -e POSTGRES_USER=movie -e POSTGRES_PASSWORD=movie -e POSTGRES_DB=movies postgres:18-alpine
```

Make a local admin key in your terminal session (it isn't stored anywhere):

```bash
export ADMIN_API_KEY=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
```

Start the API (Render-style: `PORT=10000` inside, published as 8095 on your Mac):

```bash
docker run -d --name mx-api --network mx-net -p 8095:10000 -e PORT=10000 -e DATABASE_URL=postgresql://movie:movie@mx-db:5432/movies -e ADMIN_API_KEY movie-explorer-api
```

`-e ADMIN_API_KEY` with no `=value` copies the variable from your terminal, so the key doesn't appear in the command (or your shell history).

Watch the logs (Ctrl+C stops watching, not the container):

```bash
docker logs -f mx-api
```

Add the 16 sample movies by running the seed script **inside** the running container:

```bash
docker exec mx-api python -m scripts.seed_movies
```

Try it at http://localhost:8095/docs, or:

```bash
curl -i -X POST http://localhost:8095/api/v1/movies -H 'Content-Type: application/json' -d '{}'
```

→ `401 Missing X-API-Key header.` ✅

Clean up (removes the containers, the test data and the network; the images stay cached):

```bash
docker rm -f mx-api mx-db && docker network rm mx-net
```

> Starting two containers plus a network by hand is exactly the chore that **Docker Compose** (Stage 3) replaces with one `docker compose up`.

### Step 4: Switch Render to Docker

How you do it depends on **how your Render service was created**:

**A) You created it from the Blueprint (New → Blueprint, using `render.yaml`).**
Push the commit. Render syncs the Blueprint, sees `runtime: docker`, and the next deploy builds the Dockerfile. (Changing an existing service's runtime through a Blueprint sync is supported. Changing it in the dashboard isn't.) Your env vars, including the existing `ADMIN_API_KEY`, are kept: `generateValue` only generates a value when the service is first created.

**B) You created it by hand (New → Web Service, Language: Python).**
Then Render never reads `render.yaml`, and the dashboard can't switch a service's runtime. Create a **new** web service from the same repo with **Language: Docker** (Render finds the `Dockerfile`), free plan, Frankfurt, health check path `/health`, and copy the env vars `DATABASE_URL`, `ADMIN_API_KEY` and `DEBUG=false` from the old service. When the new one is live, delete the old one. ⚠️ The new service gets a **new URL**. (Alternatively, delete the old service first and use New → Blueprint, so `render.yaml` manages it from now on.)

In both cases, a correct deploy log shows Docker steps (`FROM python:3.15-slim`, `pip install`, ...), then `Running database migrations...`, then `Uvicorn running on http://0.0.0.0:10000`.

### Step 5: Check it works (same checks as Stage 1)

```bash
curl https://YOUR-SERVICE.onrender.com/health
```

```bash
curl -i -X POST https://YOUR-SERVICE.onrender.com/api/v1/movies -H 'Content-Type: application/json' -d '{}'
```

→ `{"status":"ok","database":"ok"}`, then `401`. The data on Neon is untouched: only the way the code is packaged changed.

---

## 🧯 Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Cannot connect to the Docker daemon` / `colima is not running` | The Docker VM is off | `colima start` |
| `DEPRECATED: The legacy builder is deprecated` | Colima's docker CLI has no **buildx** plugin | Harmless for now. To silence it: `brew install docker-buildx` and follow the brew note to link the plugin |
| Container exits at once: `ADMIN_API_KEY is not set` | You didn't pass the key | `export ADMIN_API_KEY=...` and add `-e ADMIN_API_KEY` to `docker run` |
| `connection refused` to `localhost:5432` inside the container | `localhost` is the container itself (concept 7) | Use a database container on the same network (`mx-db`), or a cloud URL |
| `port is already allocated` | Something on your Mac already uses that port | Pick another left side: `-p 8096:10000` |
| `Conflict. The container name "/mx-api" is already in use` | An old container with that name exists | `docker rm -f mx-api` |
| Render deploy still says "Python" / runs `pip install` without Docker steps | The service isn't Blueprint-managed (case B) | Create a Docker service (step 4B) |
| Render: `No open ports detected` | uvicorn didn't start (check the lines above it), or it listens on 127.0.0.1 | Read the log for the real error. The script already uses `0.0.0.0:$PORT` |

Handy commands: `docker ps` (running containers), `docker ps -a` (also stopped ones), `docker logs <name>`, `docker exec -it <name> bash` (a shell **inside** the container, like `adb shell`), `docker images`, `docker system df` (disk usage), `docker image prune` (delete unused images).

---

## 📂 Important Files

| File | Role |
|---|---|
| `Dockerfile` | How the image is built and how the container starts |
| `.dockerignore` | What never goes into the image |
| `requirements.txt` | Runtime packages: the only file the image installs |
| `requirements-dev.txt` | Runtime + test packages, for your Mac |
| `scripts/start_production.sh` | The container's start command: migrate, then `exec uvicorn` |
| `render.yaml` | `runtime: docker`, `dockerfilePath`, `dockerContext`, health check, env vars |

## 🧩 Important Dockerfile instructions

| Instruction | Meaning |
|---|---|
| `FROM` | The base image to start from |
| `ENV` | Environment variables baked into the image (never secrets!) |
| `RUN` | Run a command **while building** (creates a layer) |
| `WORKDIR` | `cd` for all following instructions (and the running container) |
| `COPY src dest` | Copy files from the build context into the image |
| `USER` | Which user the following steps and the container run as |
| `EXPOSE` | Documents the port; publishes nothing |
| `HEALTHCHECK` | How Docker checks the running container is healthy |
| `CMD` | What runs **when the container starts** (`RUN` = build time, `CMD` = start time) |

---

## 🎤 Interview Notes

- **Image vs container?** An image is the read-only packaged app (a class, an APK). A container is a running instance of it (an object, the app process).
- **Docker vs a virtual machine?** A VM emulates a whole computer with its own kernel. Containers share the host's Linux kernel and only isolate processes, files and network, so they start in milliseconds and use far less memory. (On a Mac, Colima/Docker Desktop run *one* small Linux VM, and all containers share it.)
- **How do you keep images small and builds fast?** Use a slim base, put rarely changing layers first (dependencies before code), use `.dockerignore`, use no pip cache, and keep dev tools out (`requirements-dev.txt`). Next level: multi-stage builds.
- **Where do secrets go?** Never into the image. Pass them at run time as env vars (or as secret files or a secrets manager).
- **Why not run as root?** It limits the damage if the app is compromised.
- **Why `exec` and the JSON form of CMD?** So the server is PID 1 and receives `SIGTERM` for a graceful shutdown, instead of being `SIGKILL`ed after the timeout.
- **`RUN` vs `CMD`?** `RUN` runs once at build time and its result is saved in the image. `CMD` runs every time a container starts.
- **Where do database migrations run?** At container start, before the server (our script). At larger scale they move to a separate one-off "release" job, so several replicas don't all migrate at the same time.

## 📋 Learning Checklist

- [ ] I can explain image, container, layer, registry and base image, with the Android analogies.
- [ ] I know why `COPY requirements.txt` + `pip install` comes before `COPY . .`.
- [ ] I can build the image and see the cache work on a second build.
- [ ] I can run the API + a PostgreSQL container on one network, and I know why `localhost` wouldn't work.
- [ ] I can pass secrets with `-e` without typing them into the command.
- [ ] I can use `docker logs`, `docker exec` and `docker ps` to debug a container.
- [ ] I know why the container runs as `appuser`, and why uvicorn must be PID 1.
- [ ] I know which of the two ways (A or B) my Render service switches to Docker.

## 🔮 Future Improvements

1. **Stage 3: Docker Compose.** A `docker-compose.yml` with `api` + `db` (+ a volume so the data survives restarts): one `docker compose up` replaces all of step 3.
2. **Smaller image (~413 MB now).** `fastapi[standard]` pulls extras the server doesn't need (`fastapi-cloud-cli` brings Sentry and OpenTelemetry). Installing `fastapi` + `uvicorn[standard]` directly, plus a multi-stage build, could roughly halve it.
3. **CI builds the image.** GitHub Actions runs `pytest` and `docker build` on every push, so a broken Dockerfile never reaches Render.
4. **Push to a registry** (GitHub Container Registry) and deploy that exact image anywhere (Render "image" services, Cloud Run, Fly.io). Build once, deploy the same bytes everywhere.
5. **Pin the base image by digest** (`python:3.15-slim@sha256:...`) for fully reproducible builds, updated by Dependabot/Renovate.
6. **Same treatment for the other backends** (SpendWise, Evently, Momentum, ...). The async ones with arq workers become *two* containers from *one* image (API + worker), which is where Compose and Render "background workers" shine.
