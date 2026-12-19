# Flagged — Stage 2 Setup: Containers (Docker & Docker Compose)

> **CET 322:** Stage 2 — *Containers* (Week 10 · 3 marks · Lecture 4 & Lab 3)
> **Related:** [`docs/SETUP.md`](./SETUP.md) · [`Stage 1`](./SETUP_STAGE1_VM.md) · [`Stage 3`](./SETUP_STAGE3_KUBERNETES.md) · [`Stage 4`](./SETUP_STAGE4_HYBRID.md) · [`Dockerfile`](../Dockerfile) · [`docker-compose.yml`](../docker-compose.yml)

Package **Flagged** as an image (`flagged-app:1.0`) and run the app + PostgreSQL 16 as two containers on a shared Docker network with a persistent volume. Base Docker DB and env setup come from [`docs/SETUP.md`](./SETUP.md).

> [!IMPORTANT]
> Generate and pass your own `JWT_SECRET` instead of relying on fallback dev defaults (PDF Section 9).

```mermaid
flowchart LR
    Browser["Host Browser (http://127.0.0.1:8000)"] -->|"8000:8000"| App["flagged-app (flagged-app:1.0)"]
    subgraph DockerNet["Docker Network"]
        App -->|"db:5432 (DNS)"| DB["flagged-db (postgres:16)"]
    end
    DB --- Vol[("Volume: flagged_pgdata")]
```

**Prerequisites:** Docker Engine or Docker Desktop (`docker --version && docker compose version`). Run commands from repo root (`Flagged/`).
- [`Dockerfile`](../Dockerfile): `python:3.12-slim`, installs [`requirements.txt`](../requirements.txt), copies `app/`, `static/`, `scripts/`, and `model/department_model.joblib`, runs `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`.
- [`.dockerignore`](../.dockerignore): excludes `.git`, `.venv`, `.env`, `tests`, `docs`, `load_tests`, `*.md`.
- [`docker-compose.yml`](../docker-compose.yml): wires `db` (`postgres:16`, `flagged_pgdata`, `pg_isready` healthcheck) and `app` (`DATABASE_URL` → `db:5432`, `AUTO_INIT_DB=true`).

---

## 1. Generate `JWT_SECRET`

```bash
# Bash/Zsh:
export JWT_SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
# PowerShell:
# $env:JWT_SECRET = python -c "import secrets; print(secrets.token_hex(32))"
```

---

## 2. Build & Run Both Containers

Use **Option A** (explicit Docker CLI) or **Option B** (existing [`docker-compose.yml`](../docker-compose.yml)). Key difference from local setup: `DATABASE_URL` uses Docker DNS **`db:5432`**, not `127.0.0.1:5432` *(full env table in [`docs/SETUP.md`](./SETUP.md))*.

### Option A: Docker CLI (Network + Volume + Two Containers)

```bash
docker network create flagged-net
docker volume create flagged_pgdata
docker build -t flagged-app:1.0 .

# 1. PostgreSQL 16 container (PowerShell: replace `\` with backtick `` ` ``)
docker run -d --name flagged-db \
  --network flagged-net --network-alias db \
  -e POSTGRES_USER=flagged_user -e POSTGRES_PASSWORD=flagged_dev_pass -e POSTGRES_DB=flagged \
  -v flagged_pgdata:/var/lib/postgresql/data -p 5432:5432 --restart unless-stopped \
  postgres:16

docker exec flagged-db pg_isready -U flagged_user -d flagged

# 2. App container (PowerShell: use -e JWT_SECRET=$env:JWT_SECRET)
docker run -d --name flagged-app \
  --network flagged-net -p 8000:8000 \
  -e DATABASE_URL=postgresql+psycopg://flagged_user:flagged_dev_pass@db:5432/flagged \
  -e JWT_SECRET="$JWT_SECRET" -e AUTO_INIT_DB=true -e SHOW_DEMO_CREDENTIALS=true \
  --restart unless-stopped \
  flagged-app:1.0
```

### Option B: Docker Compose

```bash
docker compose up -d --build
docker compose ps
# Tag cleanly for Stages 3 & 4 (Compose names the built image <folder>-app):
docker build -t flagged-app:1.0 .
```

*(Optional — create `flagged_test` for host `pytest`: `docker exec -it flagged-db psql -U flagged_user -d flagged -c "CREATE DATABASE flagged_test;"`)*

---

## 3. Seed & Verify

`AUTO_INIT_DB=true` already applied the schema. Seed the 50 curated campus posts and photos:
```bash
docker exec -it flagged-app python scripts/seed.py --reset   # downloads photos once into .cache/seed_photos/
```
**Demo logins:** `amina.saleh@campus.edu` (28 students) / **`DemoStudent!2026`** · `nadia.mansour@campus.edu` / **`DemoOfficial!2026`**.

Open: `http://127.0.0.1:8000/health` (`{"status":"ok","db":"connected","host":"<container-id>"}`), `/`, `/auth`, `/official`, `/docs`.

---

## 4. Prove Volume Persistence & Cleanup

```bash
# Check row count, restart (or rm -f and recreate WITHOUT -v), then re-check:
docker exec -it flagged-db psql -U flagged_user -d flagged -c "SELECT count(*) FROM posts; SELECT count(*) FROM attachments;"
docker restart flagged-db flagged-app
docker exec -it flagged-db psql -U flagged_user -d flagged -c "SELECT count(*) FROM posts; SELECT count(*) FROM attachments;"
```
Reload `http://127.0.0.1:8000/` to confirm any newly created post + photo survived intact.

**Cleanup (keeps volume data):** `docker rm -f flagged-app flagged-db` *(Option A)* or `docker compose down` *(Option B — never pass `-v` unless resetting)*.

---

## 5. Measurements, Checkpoint & Troubleshooting

- **Table 7 metrics:** `docker compose up -d` → `/health` time · `docker images flagged-app:1.0 postgres:16` / `docker system df` · `docker stats --no-stream` · `docker stop flagged-app` → connection refused until restarted (DB stays intact) · effort to run 4 copies manually on ports `8001..8004` + proxy.
- **TA questions (Table 10):** *Image vs. container?* Image = immutable blueprint; container = running instance. *Why `db:5432`?* `127.0.0.1` is the app container itself; Docker DNS resolves `db` to `flagged-db`. *Why named volume?* Container layers vanish on `rm`; `flagged_pgdata` persists independently.

| Symptom | Fix |
| :--- | :--- |
| App cannot reach `127.0.0.1:5432` | Use `db:5432` on the shared user-defined Docker network. |
| `flagged-app` exits at boot | Wait for `pg_isready`, check `JWT_SECRET`, inspect `docker logs flagged-app`. |
| `port is already allocated` | Stop local Postgres/Uvicorn or map `-p 5433:5432` / `-p 8001:8000`. |
| Code edits not visible | Rebuild: `docker build -t flagged-app:1.0 .` (or `docker compose up -d --build`). |
| Stage 3 cannot find `flagged-app:1.0` | Run `docker build -t flagged-app:1.0 .` before `minikube image load`. |
