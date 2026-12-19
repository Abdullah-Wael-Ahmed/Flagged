<div align="center">

# Flagged

**University Campus Feedback & Issue Triage Platform**

A fast, stateless campus issue-reporting board built with **FastAPI**, **PostgreSQL 16**, and **Vanilla ES Modules**.
Designed for students to report and upvote campus problems with photo evidence, and for university officials to triage, deduplicate, analyze KPIs, and export CSV/PDF reports.

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-ASGI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![SQLAlchemy 2.0+](https://img.shields.io/badge/SQLAlchemy-2.0%2B-D71F00)](https://www.sqlalchemy.org/)
[![Tailwind CSS](https://img.shields.io/badge/UI-Tailwind%20%2B%20Fallback%20CSS-06B6D4?logo=tailwindcss&logoColor=white)](static/fallback.css)

[Setup Guide](docs/SETUP.md) · [Architecture](docs/ARCHITECTURE.md) · [Project Blueprint](project_blueprint.md) · [API Overview](#api-overview) · [Testing](#automated-tests)

</div>

---

## Overview

**Flagged** bridges campus issue reporting and departmental operations through a **two-role hybrid interface** backed by a **strictly 2-component stateless architecture** (FastAPI application + PostgreSQL 16):

- **Students & Campus Community (`/`, `/posts/{id}`)** browse a social-style issue feed with full-text search, multi-status & category filters, infinite scroll, atomic upvotes, threaded comments, photo evidence uploads, and optional anonymous reporting.
- **University Officials (`/official`)** operate a role-guarded triage workspace with live SQL KPIs, category/department breakdowns, inline priority & department assignment, cycle-safe duplicate linking, reversible archiving, and filtered CSV & PDF exports.

> [!TIP]
> **Ready to run locally?** Follow the step-by-step [Setup & Run Guide](docs/SETUP.md) to configure `.env`, create the PostgreSQL user & databases, initialize the schema, seed demo accounts, and launch Uvicorn.

---

## Key Features

### Student & Community Experience
- **Social Issue Feed & Deep-Linked Detail Pages**
  - Paginated feed (`20` posts/batch) powered by `IntersectionObserver` infinite scroll with a *Load More* fallback.
  - Client-side SPA routing (`history.pushState`) for `/posts/{id}` with direct URL refresh support, full-size photo lightbox, official resolution callouts, and clickable parent duplicate links.
- **PostgreSQL Full-Text Search & Faceted Filtering**
  - Instant search across `title`, `description`, and `location` backed by a stored `TSVECTOR` column (`posts.search_tsv`) and `GIN` index.
  - Filter by **Category** (`labs`, `wifi_it`, `facilities`, `academics`, `campus_services`), multi-select **Status** (`open`, `under_review`, `in_progress`, `fixed`, `closed`), and sort by **Most Upvoted**, **Newest**, or **Most Discussed**.
- **In-Memory Photo Evidence Pipeline**
  - Drag-and-drop issue modal with client-side validation and live preview (`JPEG`, `PNG`, `WebP` up to `MAX_UPLOAD_MB`).
  - Custom streaming multipart parser ([`app/routes/_multipart.py`](app/routes/_multipart.py)) avoids temporary disk spooling; [`app/services/image_service.py`](app/services/image_service.py) auto-orients via EXIF transpose, strips EXIF metadata, resizes to `<= 1200px` (Lanczos), compresses to WebP/JPEG in RAM, and stores bytes in PostgreSQL `BYTEA`.
  - Served via `/api/attachments/{id}` with `ETag` / `304 Not Modified` caching (plus `?nocache=1` for uncached bandwidth testing).
- **True Anonymous Posting & Ownership Guards**
  - Posting with `is_anonymous = true` masks `author_name` as `"Anonymous Student"` and omits `author_id` across feed, detail, CSV, and PDF outputs for guests, other students, **and university officials**.
  - Authors retain `is_owner` permissions to edit or delete their own posts while `status == 'open'`, and non-owners are blocked (`403`) from unmasking anonymous posts.
- **Race-Safe Upvotes & Threaded Comments**
  - Single-upvote-per-user enforcement via PostgreSQL `UNIQUE (post_id, user_id)` and atomic `vote_count` updates.
  - Chronological comments with distinct **Official** badges on university staff replies.

### University Official Operations (`/official`)
- **Strict Role-Based Access Control (RBAC)**
  - Every `/api/official/*` endpoint is guarded by `require_official` (`401` unauthenticated, `403` students); public registration (`POST /api/auth/register`) hardcodes `role = 'student'` to prevent privilege escalation.
- **Live SQL KPI Dashboard**
  - Real-time SQL `GROUP BY` metrics: **Total Open**, **In Progress**, **Fixed This Week**, **Urgent Unassigned**, visual breakdowns by Category & Department, top 10 unresolved issues, and a 7-day creation trend.
- **Inline Triage & Cycle-Free Duplicate Consolidation**
  - 25-row paginated triage table with inline updates for `status`, `priority` (`low`, `medium`, `high`, `urgent`), `assigned_department` (`IT`, `Facilities`, `Student Affairs`, `Academic Affairs`, `Campus Services`), `official_note`, `is_archived`, and hard deletion.
  - Duplicate linking (`duplicate_of_id`) is serialized with PostgreSQL transaction advisory lock `322002`, blocks self-links, archived targets, and transitive cycles (`A -> B -> A`), and automatically sets `status = 'closed'` unless an explicit status is provided.
- **Filtered CSV Streaming & Styled PDF Reports**
  - Shared `PostFilters` query builder ensures UI filters, CSV exports, and PDF reports match identically.
  - **CSV (`GET /api/official/export.csv`)**: Uncapped streaming download via PostgreSQL server-side cursor (`yield_per=250`).
  - **PDF (`GET /api/official/export.pdf`)**: In-memory landscape ReportLab report showing 100%-scope filtered KPIs and a capped top-issues table (`limit` `1..500`, default `100`).

### Engineering & Deployment-Ready Highlights
- **100% Stateless App Tier**: Zero runtime files written to local disk (uploads, image processing, CSV streaming, and PDF generation run strictly in RAM). Any replica can be restarted or replaced without losing state or images.
- **Multi-Replica Concurrency Safety**:
  - Stateless `bcrypt` + HS256 `PyJWT` authentication (no server session store).
  - Optional `AUTO_INIT_DB` schema bootstrap serialized with `pg_advisory_xact_lock(322001)`.
  - `GET /health` database readiness probe (`SELECT 1` -> `200` / `503`).
  - `ServedByHeaderMiddleware` stamps `X-Served-By: <hostname>` on every response and displays the serving host in the UI footer.
- **Zero-Build Frontend + Offline Fallback**: Pure HTML5 + Tailwind CDN + Vanilla ES Modules backed by [`static/fallback.css`](static/fallback.css) so all views stay clean and usable even without CDN access.
- **Realistic Campus Seeder (`SEED = 322`)**: [`scripts/seed.py`](scripts/seed.py) bulk-loads `28` believable students, `5` officials, `50` curated campus-issue posts, `675` votes, `73` comments, and `50` Wikimedia Commons photos (cached in `.cache/seed_photos/`, skipping any URL that fails to download) via `psycopg` `COPY`, and exports `load_tests/test_manifest.json`.

---

## Architecture

```mermaid
flowchart LR
    Browser["Browser UI (static/*.html + js/*.js)"] -->|"HTTP / Bearer JWT"| Middleware["FastAPI + ServedByHeaderMiddleware (app/main.py)"]
    Middleware --> Routes["Routes (auth, posts, attachments, official)"]
    Routes -->|"Auth / Validation"| Core["app/auth.py + app/schemas.py"]
    Routes -->|"RAM Multipart & Pillow"| Images["app/routes/_multipart.py + app/services/image_service.py"]
    Routes -->|"KPIs / CSV / ReportLab PDF"| Reports["app/services/report_service.py"]
    Routes -->|"SQLAlchemy 2.0 Pool"| DB["PostgreSQL 16 (5 tables + GIN search_tsv + BYTEA)"]
```

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the full module-by-module walkthrough and request lifecycle.

---

## Tech Stack

| Layer | Technology | Role |
| :--- | :--- | :--- |
| **API & Server** | Python 3.12, FastAPI, Uvicorn | REST endpoints, OpenAPI `/docs`, static UI serving, ASGI `X-Served-By` middleware |
| **Database** | PostgreSQL 16, SQLAlchemy 2.0, `psycopg` | Relational storage, `TSVECTOR` + `GIN` search, advisory locks, `BYTEA` photo blobs |
| **Security & Auth** | `bcrypt`, `PyJWT`, `pydantic[email]` | Stateless HS256 JWT tokens, role guards, strict schema & anonymity validation |
| **Media & Reports** | `Pillow`, `ReportLab`, `csv` | In-memory EXIF-stripped WebP/JPEG resizing, landscape PDF reports, streaming CSV |
| **Frontend** | HTML5, Vanilla ES Modules, Tailwind CDN + [`fallback.css`](static/fallback.css) | Zero-build student feed, post detail SPA, auth portal, and official triage dashboard |
| **Testing** | `pytest`, `httpx`, `pypdf` | Integration, RBAC, image pipeline, concurrency race, and seeder test suites |

---

## Quick Start

For full instructions covering **PostgreSQL user/database creation**, **`.env` configuration**, **seeding**, and **troubleshooting**, see **[`docs/SETUP.md`](docs/SETUP.md)**.

```powershell
# 1. Create and activate a Python 3.12 virtual environment (Windows PowerShell)
#    (macOS/Linux: source .venv/bin/activate)
uv venv --python 3.12
.\.venv\Scripts\Activate.ps1
uv pip install -r requirements.txt -r requirements-dev.txt

# 2. Configure environment variables (edit DATABASE_URL & JWT_SECRET in .env)
#    (macOS/Linux: cp .env.example .env)
Copy-Item .env.example .env

# 3. Initialize schema & optionally seed sample data (after creating PostgreSQL user & DBs)
python scripts/init_db.py
python scripts/seed.py --reset

# 4. Run the application
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Once running, open:
- **Student Feed:** http://127.0.0.1:8000/
- **Sign In / Register:** http://127.0.0.1:8000/auth
- **Official Dashboard:** http://127.0.0.1:8000/official
- **Swagger API Docs:** http://127.0.0.1:8000/docs

---

## Demo Accounts (After Seeding)

When seeded with [`scripts/seed.py`](scripts/seed.py) and `SHOW_DEMO_CREDENTIALS=true`, `/auth` provides one-click fill buttons for synthetic demo accounts:

| Role | Email | Password | Notes |
| :--- | :--- | :--- | :--- |
| **Student** | `amina.saleh@campus.edu` *(28 students total)* | `DemoStudent!2026` | Submit, edit/delete while `open`, upvote, comment |
| **Official (IT)** | `nadia.mansour@campus.edu` | `DemoOfficial!2026` | Full triage console, KPIs, CSV/PDF exports |
| **Official (Facilities)** | `tariq.haddad@campus.edu` | `DemoOfficial!2026` | Department: `Facilities` |
| **Official (Student Affairs)** | `layla.darwish@campus.edu` | `DemoOfficial!2026` | Department: `Student Affairs` |
| **Official (Academic Affairs)** | `karim.nasser@campus.edu` | `DemoOfficial!2026` | Department: `Academic Affairs` |
| **Official (Campus Services)** | `omar.khalil@campus.edu` | `DemoOfficial!2026` | Department: `Campus Services` |

---

## API Overview

Interactive OpenAPI documentation is served automatically at `/docs` and `/redoc`.

<details>
<summary><strong>UI Routes, Health & Config</strong></summary>

| Method & Path | Access | Description |
| :--- | :--- | :--- |
| `GET /` | Public | Student feed, filters, submit/edit modal |
| `GET /posts/{post_id}` | Public | Deep-linked post detail & comments shell |
| `GET /official` | Public shell *(API guarded)* | University Official triage dashboard |
| `GET /auth` | Public | Unified Sign In / Student Register portal |
| `GET /health` | Public | Executes `SELECT 1` on PostgreSQL (`200 OK` or `503`) |
| `GET /api/config` | Public | Returns `show_demo_credentials` and `max_upload_mb` |

</details>

<details>
<summary><strong>Authentication & Posts (<code>/api/auth</code>, <code>/api/posts</code>, <code>/api/attachments</code>)</strong></summary>

| Method & Path | Auth | Description |
| :--- | :--- | :--- |
| `POST /api/auth/register` | Public | Register a new `student` account; returns JWT + user |
| `POST /api/auth/login` | Public | Verify `bcrypt` credentials; returns JWT + user |
| `GET /api/auth/me` | Bearer JWT | Return current user profile and role |
| `GET /api/posts` | Public *(opt. JWT)* | Search/filter/sort feed (`q`, `category`, `status`, `priority`, `department`, `sort`, `limit`, `offset`) |
| `POST /api/posts` | Bearer JWT | Create issue via JSON or `multipart/form-data` with optional `photo` |
| `GET /api/posts/{id}` | Public *(opt. JWT)* | Post detail, attachment metadata, duplicate parent, comments |
| `PATCH /api/posts/{id}` | Owner (`open`) / Official | Edit title, description, category, location, or `is_anonymous` |
| `DELETE /api/posts/{id}` | Owner (`open`) / Official | Hard-delete post and cascade attachment, votes, and comments |
| `POST /api/posts/{id}/vote` | Bearer JWT | Atomic upvote toggle (`{ voted, vote_count }`) |
| `POST /api/posts/{id}/comments` | Bearer JWT | Append comment and atomically increment `comment_count` |
| `GET /api/attachments/{id}` | Public | Stream image bytes (`ETag` / `304`, supports `?nocache=1`) |

</details>

<details>
<summary><strong>University Official Operations (<code>/api/official</code> — Official Role Required)</strong></summary>

| Method & Path | Auth | Description |
| :--- | :--- | :--- |
| `PATCH /api/official/posts/{id}/triage` | Official | Update `status`, `priority`, `assigned_department`, `duplicate_of_id` (auto-closes unless `status` provided), `official_note`, `is_archived` |
| `GET /api/official/summary` | Official | Live KPI counts, breakdowns, top 10 unresolved issues, 7-day trend |
| `GET /api/official/export.csv` | Official | Uncapped streaming CSV matching active filters |
| `GET /api/official/export.pdf` | Official | Styled landscape ReportLab PDF (`limit` `1..500`, default `100`) |

</details>

---

## Automated Tests

Tests run against a dedicated PostgreSQL database named **`flagged_test`** (enforced by a safety check in [`tests/conftest.py`](tests/conftest.py) so development data in `flagged` is never modified).

```powershell
pytest -v
```

| Test Suite | Coverage |
| :--- | :--- |
| [`tests/test_phase1_foundation.py`](tests/test_phase1_foundation.py) | Idempotent DDL, concurrent advisory-lock initialization, constraints, cascades, `search_tsv`, `/health`, env config |
| [`tests/test_phase2_auth.py`](tests/test_phase2_auth.py) | Registration, role escalation protection, login, JWT expiry/validation, `/api/auth/me` |
| [`tests/test_phase2_posts_and_search.py`](tests/test_phase2_posts_and_search.py) | JSON & multipart creation, anonymity masking, `TSVECTOR` search, filters, sorting, edit/delete rules, comments |
| [`tests/test_phase2_attachments.py`](tests/test_phase2_attachments.py) | EXIF transpose/stripping, resizing, upload size limits (`413`), zero temp files, `ETag` / `304` / `?nocache=1` |
| [`tests/test_phase2_concurrency.py`](tests/test_phase2_concurrency.py) | Multi-threaded same-user vote races, multi-user vote races, and concurrent comment counters |
| [`tests/test_phase3_official.py`](tests/test_phase3_official.py) | Official RBAC, partial triage updates, duplicate cycle detection, KPIs, streaming CSV, and ReportLab PDF checks |
| [`tests/test_phase4_ui_routes.py`](tests/test_phase4_ui_routes.py) | HTML shell routes, static asset MIME types, offline `fallback.css` references, `/api/config` |
| [`tests/test_phase5_seeder.py`](tests/test_phase5_seeder.py) | `--small` seed determinism, exact row/counter invariants, valid Pillow images, manifest credential checks |

---

## Project Structure & Documentation

```text
Flagged/
├── app/
│   ├── main.py                  # FastAPI app factory, ServedByHeaderMiddleware, /health, HTML routes
│   ├── config.py                # Strict environment variable & .env parser
│   ├── database.py              # SQLAlchemy 2.0 engine, connection pool, get_db dependency
│   ├── models.py                # ORM models (User, Post, Attachment, Vote, Comment) & enums
│   ├── schemas.py               # Pydantic v2 validation, DTO builders, anonymity masking
│   ├── auth.py                  # bcrypt hashing, HS256 JWT helpers, RBAC dependencies
│   ├── routes/                  # Auth, posts, attachments, official triage & helper modules
│   └── services/                # In-memory Pillow image pipeline & ReportLab/CSV reporting
├── static/                      # Zero-build HTML5 pages, fallback.css, Vanilla JS ES Modules
├── scripts/
│   ├── schema.sql               # PostgreSQL 16 DDL + GIN & composite indexes
│   ├── init_db.py               # Advisory-locked schema initializer
│   └── seed.py                  # Realistic campus seeder (50 curated posts + cached photos)
├── tests/                       # Pytest integration & concurrency suites (targets flagged_test)
├── docs/
│   ├── SETUP.md                 # Complete setup guide (.env, DB/user creation, running & testing)
│   ├── ARCHITECTURE.md          # Codebase guide (Express MVC mental model)
│   └── PLAN.md                  # Phased implementation & verification plan
├── .env.example                 # Environment variable template
├── project_blueprint.md         # CET 322 Track B engineering specification
├── requirements.txt             # Production runtime dependencies
└── requirements-dev.txt         # Automated test dependencies
```
