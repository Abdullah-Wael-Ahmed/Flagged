# Flagged — Local Setup & Run Guide

> **Related Docs:** [`README.md`](../README.md) · [`docs/ARCHITECTURE.md`](./ARCHITECTURE.md) · [`docs/PLAN.md`](./PLAN.md)

This guide walks you through everything needed to run **Flagged** locally from scratch: installing Python 3.12 and PostgreSQL 16, installing Python dependencies, creating the PostgreSQL user and databases, creating and filling `.env`, initializing and seeding the database, starting the FastAPI server, running the test suite, and deactivating the virtual environment.

---

## Prerequisites

- **Python 3.12** (tested with `3.12.4`; uses `StrEnum` and Python 3.12 typing)
- **PostgreSQL 16** (either a local installation with `psql`, or Docker)
- **Optional:** [`uv`](https://docs.astral.sh/uv/) for faster virtual environment creation and package installation

### Installing Python 3.12

- **Windows (PowerShell):**
  ```powershell
  winget install Python.Python.3.12
  py -3.12 --version
  ```
  *(Alternatively, download the installer from [python.org](https://www.python.org/downloads/) and check **"Add python.exe to PATH"** during setup.)*

- **macOS (Homebrew):**
  ```bash
  brew install python@3.12
  python3.12 --version
  ```

- **Linux (Ubuntu / Debian):**
  ```bash
  sudo apt update && sudo apt install -y python3.12 python3.12-venv
  python3.12 --version
  ```

*(If you use `uv`, you can also install Python 3.12 on any OS with `uv python install 3.12`.)*

### Installing PostgreSQL 16

- **Windows (PowerShell):**
  ```powershell
  winget install PostgreSQL.PostgreSQL.16
  psql --version
  ```
  *(Alternatively, use the [official PostgreSQL Windows installer](https://www.postgresql.org/download/windows/). Remember the `postgres` superuser password you set during installation, and if `psql` is not recognized, add `C:\Program Files\PostgreSQL\16\bin` to your system `PATH` and reopen PowerShell.)*

- **macOS (Homebrew):**
  ```bash
  brew install postgresql@16
  brew services start postgresql@16
  psql --version
  ```
  *(If `psql` is not found on Apple Silicon/Intel Macs, add `$(brew --prefix postgresql@16)/bin` to your shell `PATH`.)*

- **Linux (Ubuntu / Debian):**
  ```bash
  sudo apt update && sudo apt install -y postgresql-16
  sudo systemctl enable --now postgresql
  psql --version
  ```
  *(On Ubuntu 24.04+, `postgresql` installs PostgreSQL 16 by default.)*

- **Alternative (Docker):** If you prefer not to install PostgreSQL locally, install Docker and use the `postgres:16` container in **Step 2 (Option B)** below.

---

## 1. Create a Virtual Environment & Install Dependencies

From the project root (`Flagged/`):

### Option A: Using `uv` (Recommended)

**Windows (PowerShell):**
```powershell
uv venv --python 3.12
.\.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt -r requirements-dev.txt
```

**macOS / Linux (Bash/Zsh):**
```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install -r requirements.txt -r requirements-dev.txt
```

### Option B: Using Standard `python` + `pip`

**Windows (PowerShell):**
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
```

**macOS / Linux (Bash/Zsh):**
```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

> [!NOTE]
> `requirements.txt` contains production runtime packages only (`fastapi`, `uvicorn[standard]`, `sqlalchemy>=2.0`, `psycopg[binary]`, `bcrypt`, `PyJWT`, `pydantic[email]`, `python-multipart`, `Pillow`, `reportlab`, `python-dotenv`).
> `requirements-dev.txt` adds automated testing tools (`pytest`, `httpx`, `pypdf`). Omit `-r requirements-dev.txt` if you only want to run the app.
> To exit the virtual environment at any time, run `deactivate` (see **Step 8**).

---

## 2. Create the PostgreSQL User & Databases

Flagged uses two databases in PostgreSQL 16:
1. **`flagged`** — primary application database (development / demo data)
2. **`flagged_test`** — isolated database strictly required by `pytest` ([`tests/conftest.py`](../tests/conftest.py) truncates tables between tests and refuses to run against any database not named `flagged_test`)

Choose **either** a local PostgreSQL 16 installation or a Docker container.

### Option A: Local PostgreSQL 16 (`psql`)

1. Open a PostgreSQL superuser session (or use pgAdmin's Query Tool):

   **Linux (Ubuntu / Debian):**
   ```bash
   sudo -u postgres psql
   ```

   **Windows (PowerShell):**
   ```powershell
   psql -U postgres -h 127.0.0.1
   ```

   **macOS (Homebrew):**
   ```bash
   psql postgres
   ```
2. Create the application role/user and both databases:
   ```sql
   CREATE USER flagged_user WITH PASSWORD 'flagged_dev_pass';
   CREATE DATABASE flagged OWNER flagged_user;
   CREATE DATABASE flagged_test OWNER flagged_user;
   \q
   ```
   *(Replace `'flagged_dev_pass'` with your own strong password. If your password includes URL-reserved characters such as `@`, `:`, `/`, `#`, `?`, or `%`, URL-encode them inside `DATABASE_URL` and `TEST_DATABASE_URL`, or use alphanumeric characters plus `-` / `_`.)*

3. *(Only if the database already existed and was not created with `OWNER flagged_user`)* grant schema permissions in both databases:
   ```sql
   \c flagged
   GRANT ALL ON SCHEMA public TO flagged_user;
   \c flagged_test
   GRANT ALL ON SCHEMA public TO flagged_user;
   ```

4. Quick verification that `flagged_user` can connect:
   ```bash
   psql -U flagged_user -h 127.0.0.1 -d flagged -c "SELECT current_user, current_database();"
   ```

### Option B: Docker PostgreSQL 16 Container

**Windows (PowerShell):**
```powershell
docker run -d --name flagged-pg16 `
  -e POSTGRES_USER=flagged_user `
  -e POSTGRES_PASSWORD=flagged_dev_pass `
  -e POSTGRES_DB=flagged `
  -p 5432:5432 `
  postgres:16

docker exec -it flagged-pg16 psql -U flagged_user -d flagged -c "CREATE DATABASE flagged_test;"
```

**macOS / Linux (Bash/Zsh):**
```bash
docker run -d --name flagged-pg16 \
  -e POSTGRES_USER=flagged_user \
  -e POSTGRES_PASSWORD=flagged_dev_pass \
  -e POSTGRES_DB=flagged \
  -p 5432:5432 \
  postgres:16

docker exec -it flagged-pg16 psql -U flagged_user -d flagged -c "CREATE DATABASE flagged_test;"
```

*(Note: Because `POSTGRES_USER=flagged_user` is passed to the `postgres:16` image, the container automatically creates `flagged_user` and the `flagged` database owned by that user.)*

---

## 3. Create & Fill the `.env` File

### A. Copy `.env.example` to `.env`

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```

**macOS / Linux (Bash/Zsh):**
```bash
cp .env.example .env
```

> [!IMPORTANT]
> `.env` is gitignored. Never commit `.env` with real credentials. On startup, [`app/config.py`](../app/config.py) calls `load_dotenv(override=False)`, meaning `.env` fills any variables not already exported in your shell/container environment.

### B. Generate a Strong `JWT_SECRET`

Activate `.venv` (if not already active) and run this one-liner to generate a random 64-character hex signing key:

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
python -c "import secrets; print(secrets.token_hex(32))"
```

**macOS / Linux (Bash/Zsh):**
```bash
source .venv/bin/activate
python -c "import secrets; print(secrets.token_hex(32))"
```

Copy the output string into `JWT_SECRET=` in `.env`.

### C. Fill Every Variable in `.env`

Open `.env` in your editor and configure the values based on the reference below:

| Variable | Required? | Default in `app/config.py` | Allowed Values / Format | How to Fill It |
| :--- | :---: | :---: | :--- | :--- |
| `DATABASE_URL` | **Yes** | *(none — fails if blank)* | `postgresql+psycopg://<user>:<pass>@<host>:<port>/<db>` | Match the user, password, host, port, and `flagged` database from Step 2. |
| `TEST_DATABASE_URL` | For `pytest` | Falls back to dev test default in `conftest.py` | Must end in `/flagged_test` | Match the user, password, host, port, and `flagged_test` database. |
| `JWT_SECRET` | **Yes** | *(none — fails if blank)* | Non-blank secret string | Paste the 64-char hex output from `secrets.token_hex(32)`. |
| `JWT_EXPIRE_MINUTES` | No | `120` | Integer `>= 1` | Access token lifetime in minutes (e.g. `120` = 2 hours). |
| `DB_POOL_SIZE` | No | `10` | Integer `>= 1` | Base SQLAlchemy connection pool size per Uvicorn worker. |
| `DB_MAX_OVERFLOW` | No | `20` | Integer `>= 0` | Extra temporary connections allowed above `DB_POOL_SIZE`. |
| `BCRYPT_ROUNDS` | No | `10` | Integer `4..31` | Password hashing cost factor (`10` balances security and speed; tests force `4`). |
| `MAX_UPLOAD_MB` | No | `5` | Integer `>= 1` | Max raw uploaded photo size in MB before in-memory Pillow resize. |
| `APP_PORT` | No | `8000` | Integer `1..65535` | Validated port setting matching the `--port` passed to `uvicorn`. |
| `AUTO_INIT_DB` | No | `false` *(template sets `true`)* | `true` / `false` (`1`/`0`, `yes`/`no`, `on`/`off`) | `true` automatically runs `init_db()` (advisory-locked DDL) on FastAPI startup; `false` requires running `python scripts/init_db.py` manually. |
| `SHOW_DEMO_CREDENTIALS` | No | `true` | `true` / `false` | `true` shows the quick-fill Synthetic Demo Credentials helper card on `/auth`; set `false` when hiding demo logins. |

### D. Complete Example `.env`

If you used `flagged_user` / `flagged_dev_pass` on local port `5432`, your filled `.env` looks like this (with your own generated `JWT_SECRET`):

```env
# PostgreSQL 16 connection strings (dev database and isolated pytest database)
DATABASE_URL=postgresql+psycopg://flagged_user:flagged_dev_pass@127.0.0.1:5432/flagged
TEST_DATABASE_URL=postgresql+psycopg://flagged_user:flagged_dev_pass@127.0.0.1:5432/flagged_test

# Stateless JWT signing secret (generate via: python -c "import secrets; print(secrets.token_hex(32))")
JWT_SECRET=9f3c7e1a5b8d2046c4a1e8b3d7f29014a6c8e2b4d0f135792468ace13579bdf0
JWT_EXPIRE_MINUTES=120

# Tunable SQLAlchemy connection pool settings (per worker/replica)
DB_POOL_SIZE=10
DB_MAX_OVERFLOW=20

# Password hashing cost factor (4..31; 10 balances security and CPU stress-test realism)
BCRYPT_ROUNDS=10

# Maximum raw photo upload size in megabytes before Pillow resize/compression
MAX_UPLOAD_MB=5

# HTTP listen port (1..65535)
APP_PORT=8000

# Optional advisory-locked schema initialization on FastAPI startup (true/false)
AUTO_INIT_DB=true

# Toggle synthetic demo credentials helper card on /auth (true/false)
SHOW_DEMO_CREDENTIALS=true
```

---

## 4. Initialize the Database Schema

Activate `.venv` (if not already active) and apply [`scripts/schema.sql`](../scripts/schema.sql) to your `flagged` database using the advisory-locked initializer:

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
python scripts/init_db.py
```

**macOS / Linux (Bash/Zsh):**
```bash
source .venv/bin/activate
python scripts/init_db.py
```

Expected output:
```text
Database schema initialized successfully.
```

What this does:
- Acquires PostgreSQL transaction-scoped advisory lock `322001` (`pg_advisory_xact_lock`).
- Idempotently creates all 5 tables (`users`, `posts`, `attachments`, `votes`, `comments`) and 6 indexes (including the `GIN` index on `posts.search_tsv`).
- Safe to run multiple times or concurrently across replicas (`CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`).

---

## 5. Seed Synthetic Data & Demo Accounts (Recommended)

Public registration on `/auth` only creates `student` accounts (`role = 'student'`). Seeding populates realistic campus issues, upvotes, comments, synthetic Pillow evidence images, and the **5 University Official accounts**.

Choose one of two dataset sizes (`SEED = 322` deterministic):

### Option A: Fast Local Dev Dataset (`--small`)
Creates `50` students, `5` officials, `500` posts, `50` Pillow JPEG attachments, `2,500` votes, and `1,000` comments:

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
python scripts/seed.py --small --reset
```

**macOS / Linux (Bash/Zsh):**
```bash
source .venv/bin/activate
python scripts/seed.py --small --reset
```

### Option B: Full Benchmark Dataset (Default)
Creates `200` students, `5` officials, `10,000` posts, `1,000` Pillow JPEG attachments, `50,000` votes, and `20,000` comments:

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
python scripts/seed.py --reset
```

**macOS / Linux (Bash/Zsh):**
```bash
source .venv/bin/activate
python scripts/seed.py --reset
```

> [!NOTE]
> - Omit `--reset` only on an empty database; if data already exists, `seed.py` refuses to overwrite it unless `--reset` is passed (which runs `TRUNCATE TABLE ... RESTART IDENTITY CASCADE`).
> - Both modes export `load_tests/test_manifest.json` (gitignored) with valid synthetic emails, passwords, hot post IDs, and attachment IDs.

### Seeded Login Credentials

- **Students:** `student_001@campus.test` … `student_050@campus.test` (or `student_200@campus.test` in full mode) — Password: **`DemoStudent!2026`**
- **University Officials** (Password: **`DemoOfficial!2026`**):
  - `official_it@campus.test` (`IT`)
  - `official_facilities@campus.test` (`Facilities`)
  - `official_affairs@campus.test` (`Student Affairs`)
  - `official_academics@campus.test` (`Academic Affairs`)
  - `official_services@campus.test` (`Campus Services`)

---

## 6. Run the Application

Activate `.venv` (if not already active) and start Uvicorn from the repository root (`Flagged/`):

### Development Mode (Auto-Reload)

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**macOS / Linux (Bash/Zsh):**
```bash
source .venv/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Single-Worker Server Mode (All Interfaces)

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

**macOS / Linux (Bash/Zsh):**
```bash
source .venv/bin/activate
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

### Verify the Running App
Open these URLs in your browser (or check `/health` via `curl` / `Invoke-RestMethod`):

| Page / Endpoint | URL | What to Expect |
| :--- | :--- | :--- |
| **Health Probe** | http://127.0.0.1:8000/health | `{"status":"ok","db":"connected","host":"<your-hostname>"}` |
| **Student Feed** | http://127.0.0.1:8000/ | Campus issues feed, search/filter bar, `+ Report Issue` modal |
| **Sign In / Register** | http://127.0.0.1:8000/auth | Student/Official sign-in, Student registration, Demo Credentials card |
| **Official Dashboard** | http://127.0.0.1:8000/official | Role-guarded KPI cards, breakdowns, inline triage table, CSV/PDF exports |
| **Swagger UI** | http://127.0.0.1:8000/docs | Interactive OpenAPI explorer for all `/api/*` endpoints |
| **ReDoc** | http://127.0.0.1:8000/redoc | Reference API documentation |

---

## 7. Run Automated Tests

Ensure `requirements-dev.txt` is installed and the `flagged_test` database exists (from Step 2), activate `.venv` (if not already active), and run:

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
pytest -v
```

**macOS / Linux (Bash/Zsh):**
```bash
source .venv/bin/activate
pytest -v
```

- [`tests/conftest.py`](../tests/conftest.py) automatically initializes the schema on `flagged_test` once per session, sets `bcrypt_rounds=4` for fast test execution, and truncates `flagged_test` before each test without touching your `flagged` dev database.

---

## 8. Deactivating the Virtual Environment

When you are finished working on the project:

1. If Uvicorn is still running in your terminal, stop it first by pressing `Ctrl+C`.
2. Deactivate the virtual environment (works the same in Windows PowerShell, Command Prompt, and macOS/Linux Bash/Zsh):
   ```powershell
   deactivate
   ```

This removes `(.venv)` from your prompt and restores your terminal's original `PATH` and environment variables. To resume later, reactivate with `.\.venv\Scripts\Activate.ps1` (Windows PowerShell) or `source .venv/bin/activate` (macOS/Linux).

---

## Troubleshooting

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `ValueError: DATABASE_URL environment variable is required and must not be blank` (or `JWT_SECRET`) | `.env` wasn't created, isn't in the repo root, or has an empty value | Run `Copy-Item .env.example .env` (or `cp .env.example .env`) in `Flagged/` and set both `DATABASE_URL` and `JWT_SECRET`. |
| `psycopg.OperationalError` / connection refused on `127.0.0.1:5432` | PostgreSQL isn't running or listens on another port | Start your PostgreSQL service (`docker start flagged-pg16` if using Docker) and verify host/port `5432` in `.env`. |
| `FATAL: database "flagged" does not exist` | Databases weren't created before running `init_db.py` / `uvicorn` | Run the `CREATE DATABASE flagged` and `CREATE DATABASE flagged_test` commands from Step 2. |
| `permission denied for schema public` | Database exists without `OWNER flagged_user` or schema grants | Connect as `postgres` and run `GRANT ALL ON SCHEMA public TO flagged_user;` on `flagged` and `flagged_test`. |
| `RuntimeError: Refusing to run tests against database ...` | `TEST_DATABASE_URL` points to a DB other than `flagged_test` | Set `TEST_DATABASE_URL=postgresql+psycopg://flagged_user:<pass>@127.0.0.1:5432/flagged_test` in `.env`. |
| PowerShell blocks `.\.venv\Scripts\Activate.ps1` | Windows execution policy restricts local scripts | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or invoke `.venv\Scripts\python.exe -m uvicorn app.main:app --reload` directly without activating. |
| Connection fails when password contains `@`, `:`, `/`, or `#` | Unencoded URL delimiters break `DATABASE_URL` parsing | URL-encode special characters in the password (or regenerate a password using letters, digits, `-`, and `_`). |
