# ☁️ Deployment: Movie Explorer API on AWS EC2 (next to SpendWise)

> **Goal:** run this API on the same EC2 instance as SpendWise, at its own path:
> **`https://<domain>/movieexplorer/`** (SpendWise: `https://<domain>/spendwise/`).
>
> **Stack:** git pull + Python venv + systemd + Nginx + HTTPS, the same scripts-over-SSH setup as SpendWise. The instance itself (Frankfurt, `t3.micro`, Ubuntu, Elastic IP, security group 22/80/443) and every concept are explained in SpendWise-APi's [docs/DEPLOY_EC2.md](https://github.com/MuhammadFaheemAkram/SpendWise-APi/blob/main/docs/DEPLOY_EC2.md). This page covers what's different.

---

## 🏗 The picture

```
 phone ──HTTPS──► Nginx :443  (one site, one certificate: /etc/nginx/sites-available/apis)
                    ├─ /spendwise/...      ──► spendwise-api.service      127.0.0.1:8000
                    └─ /movieexplorer/...  ──► movieexplorer-api.service  127.0.0.1:8001 ──► Neon (movie DB)
```

| File | Role |
|---|---|
| `deploy/ec2/setup_server.sh` | **Once per server:** packages, swap and uv (skipped if SpendWise already did them), the `movieexplorer` user, clone + venv in `/opt/movieexplorer/movieexplorer-api`, secrets file, systemd unit, this API's Nginx path, first deploy. Safe to run again |
| `deploy/ec2/deploy.sh` | **Every deploy:** `git pull --ff-only` → `uv pip install` → `alembic upgrade head` → restart → wait for `/health` |
| `deploy/ec2/movieexplorer-api.service` | systemd unit: `127.0.0.1:8001`, `ROOT_PATH=/movieexplorer`, `RUN_MIGRATIONS=false`, restart on crash, sandboxed |
| `deploy/ec2/nginx-apis.conf` | The shared Nginx site (same file as in SpendWise-APi; whichever API is set up first creates it) |
| `deploy/ec2/nginx-location-movieexplorer.conf` | This API's path: `/movieexplorer/` → `127.0.0.1:8001` (`/etc/nginx/apis.d/movieexplorer.conf`) |
| `deploy/ec2/movieexplorer.env.example` | Template for `/etc/movieexplorer/movieexplorer.env` (`DATABASE_URL`, `ADMIN_API_KEY`) |
| `scripts/start_production.sh` | Now reads `RUN_MIGRATIONS`, `HOST` and `ROOT_PATH` too. Docker and Render set none of them, so they behave as before |

**How the path works:** Nginx strips `/movieexplorer` before passing the request on, so the API's routes don't change. `ROOT_PATH=/movieexplorer` (`uvicorn --root-path`) makes the URLs the app builds itself include the prefix, so Swagger at `/movieexplorer/docs` loads `/movieexplorer/openapi.json`.

---

## 🛠 Deploy it (once)

**0. Order matters on the existing server.** SpendWise must be on the shared site first (its updated `setup_server.sh` moves it from `/` to `/spendwise/`). This script checks and stops with that instruction if SpendWise still has its old site. On a fresh server it doesn't matter.

**1. Log in and run the setup:**

```bash
ssh spendwise-ec2
curl -fsSLO https://raw.githubusercontent.com/MuhammadFaheemAkram/MovieExplorer-APi/main/deploy/ec2/setup_server.sh
sudo bash setup_server.sh
```

It reuses the shared site's domain and HTTPS certificate, so there's no certbot step when SpendWise already has HTTPS.

**2. Fill in the secrets:**

```bash
sudo nano /etc/movieexplorer/movieexplorer.env
```

- `DATABASE_URL`: the **movie** database's Neon direct URL (Render → movie-explorer-api → Environment), not SpendWise's.
- `ADMIN_API_KEY`: Render's value keeps the apps working with the same key, or generate a new one with the command in the file.

**3. First deploy:**

```bash
sudo bash /opt/movieexplorer/movieexplorer-api/deploy/ec2/deploy.sh
```

→ `Healthy: {"status":"ok","database":"ok"}` and the public URL. From your Mac: `https://<domain>/movieexplorer/docs`.

---

## 🔁 Every deploy after that

Push to GitHub, then:

```bash
ssh spendwise-ec2 'sudo bash /opt/movieexplorer/movieexplorer-api/deploy/ec2/deploy.sh'
```

It only restarts `movieexplorer-api`; SpendWise keeps running.

| Task | Command |
|---|---|
| Status | `sudo systemctl status movieexplorer-api` |
| Live logs | `sudo journalctl -u movieexplorer-api -f` |
| Restart without deploying | `sudo systemctl restart movieexplorer-api` |
| Both APIs' paths | `ls /etc/nginx/apis.d/` |
| Memory with both APIs | `free -h` |

**The apps:** the base URL for the EC2 server is `https://<domain>/movieexplorer/` (the Render URL keeps working on its own).
