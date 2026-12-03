# Flagged — Phased Implementation & Verification Plan

> **Source Specification:** [`project_blueprint.md`](../project_blueprint.md)
> **Track:** CET 322 — Track B (Education)
> **Scope:** Full application codebase, deterministic synthetic seeder, and Locust + k6 performance test suite — architected to be **100% Docker & Kubernetes ready** with zero deployment files added yet (Stages 1–4 deployment will be executed manually).

---

## 1. Confirmed Architecture & Design Decisions

All foundational decisions below are locked in before Phase 1 begins:

| Decision Area | Locked-In Choice |
| :--- | :--- |
| **Phase Strategy** | 6 focused layer-by-layer phases (Foundation → Core Backend API → Official Backend API → Frontend UI → Seeder → Load Suite). |
| **Deployment Boundary** | No `Dockerfile`, `docker-compose.yml`, or K8s manifests in the repo yet. App is strictly 12-factor, stateless, and replica-safe so Stages 1–4 require zero code edits. |
| **Local Python Runtime** | Isolated **Python 3.12** `.venv` created via `uv venv --python 3.12`, installing from plain `requirements.txt` (zero `uv` lock-in for VMs/Docker). |
| **Local PostgreSQL 16** | One-liner local `postgres:16` Docker container hosting two databases: `flagged` (dev) and `flagged_test` (automated `pytest` runs). |
| **Testing Strategy** | Automated `pytest` + `httpx`/`TestClient` against real PostgreSQL 16 (`flagged_test`), including multi-threaded concurrency tests; test packages isolated in `requirements-dev.txt`; structured manual browser QA checklist for Phase 4 UI. |
| **Schema Initialization** | Idempotent `scripts/schema.sql` (`IF NOT EXISTS`) as single source of truth + `scripts/init_db.py` CLI runner + optional `AUTO_INIT_DB=false` FastAPI startup hook wrapped in a PostgreSQL `pg_advisory_lock` so multi-replica K8s boots never collide. |
| **Frontend Routing** | Keep strictly the 3 HTML files (`static/index.html`, `static/official.html`, `static/auth.html`) served via clean FastAPI routes: `/` and `/posts/{id}` → `index.html` (with Submit/Edit modal), `/official` → `official.html`, `/auth` → `auth.html`. |
| **Anonymous Posts** | When `is_anonymous = true`, always return `author_name = "Anonymous Student"` and omit `author_id` for guests, other students, **and officials** (`author_id` stays DB-internal only). Return `is_owner: true` to the post author so Edit/Delete works while `status == 'open'`. |
| **Delete vs. Archive** | `DELETE /api/posts/{id}` performs a **hard delete** (cascading votes, comments, attachment) for the student author (only while `status == 'open'`, else `409 Conflict`) and for officials (any status). Reversible soft-archiving uses `PATCH /api/official/posts/{id}/triage` (`is_archived = true/false`). |
| **PDF vs. CSV Export Bounds** | `GET /api/official/export.pdf` aggregates KPI summary across **100% of matching filtered rows** and caps the detailed issues table to **top 100 rows** by default (optional `?limit=` up to `500`) to keep 40-VU stress tests bounded in memory. `GET /api/official/export.csv` streams **all** matching rows uncapped. |
| **Duplicate Linking** | `duplicate_of_id` rejects non-existent targets, archived targets, self-links, and transitive cycles (`A → B → A`), and **auto-sets `status = 'closed'`** unless an explicit `status` is passed in the same request. |
| **Load-Test Verification** | Phase 5 tests `--small` determinism & invariants in `pytest` plus one full 10,000-post seed verification; Phase 6 runs Locust headless smoke (verifying HTML + CSV reports) and all 5 k6 scripts in smoke mode via Docker `grafana/k6` (with native `k6` CLI documented as an alternative). |

---

## 2. Docker & Kubernetes Readiness Guardrails (Enforced Across Every Phase)

Every phase must preserve these invariants so building VM, Docker, K8s, and Hybrid deployments later requires zero source changes:

1. **Strict Environment Configuration:** All runtime config (`DATABASE_URL`, `JWT_SECRET`, `JWT_EXPIRE_MINUTES`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `BCRYPT_ROUNDS`, `MAX_UPLOAD_MB`, `APP_PORT`, `AUTO_INIT_DB`, `SHOW_DEMO_CREDENTIALS`) is read strictly from environment variables via `app/config.py`. `.env.example` is committed; `.env` is gitignored.
2. **100% Stateless Execution:** Zero files written to container/host disk at runtime. `Pillow` photo processing, CSV streaming, and `ReportLab` PDF rendering happen exclusively in memory (`io.BytesIO`).
3. **Multi-Replica Data Integrity:** No in-memory sessions or caches for business state; JWT auth is stateless; vote uniqueness is enforced by PostgreSQL `UNIQUE(post_id, user_id)`; counters (`vote_count`, `comment_count`) use atomic SQL increments/decrements inside DB transactions; `AUTO_INIT_DB` uses `pg_advisory_lock`.
4. **Standardized Process & Probes:** Single clean entrypoint `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`, `GET /health` checking `SELECT 1` (`200` / `503`), and `X-Served-By: <hostname>` header on every HTTP response.
5. **Separated Dependency Files:**
   - `requirements.txt` — production app runtime only (keeps Docker image small).
   - `requirements-dev.txt` — automated test tooling (`pytest`, `httpx`, `pypdf`).
   - `load_tests/requirements-test.txt` — performance tooling (`locust`).

---

## 3. Local Environment Setup (One-Time Prerequisite Before Phase 1)

### A. Python 3.12 Virtual Environment (`uv`)
```powershell
uv venv --python 3.12
.\.venv\Scripts\Activate.ps1
python --version  # Expect: Python 3.12.x
```

### B. Local PostgreSQL 16 Container (Dev + Test DBs)
```powershell
docker run -d --name flagged-pg16 `
  -e POSTGRES_USER=flagged_user `
  -e POSTGRES_PASSWORD=flagged_dev_pass `
  -e POSTGRES_DB=flagged `
  -p 5432:5432 `
  postgres:16

# Create the isolated automated test database
docker exec -it flagged-pg16 psql -U flagged_user -d flagged -c "CREATE DATABASE flagged_test;"
```

### C. Environment Variables (`.env`)
Copy `.env.example` → `.env` and ensure:
```env
DATABASE_URL=postgresql+psycopg://flagged_user:flagged_dev_pass@127.0.0.1:5432/flagged
TEST_DATABASE_URL=postgresql+psycopg://flagged_user:flagged_dev_pass@127.0.0.1:5432/flagged_test
JWT_SECRET=dev_local_secret_change_me_to_64_char_hex_in_prod_0123456789abcdef
JWT_EXPIRE_MINUTES=120
DB_POOL_SIZE=10
DB_MAX_OVERFLOW=20
BCRYPT_ROUNDS=10
MAX_UPLOAD_MB=5
APP_PORT=8000
AUTO_INIT_DB=false
SHOW_DEMO_CREDENTIALS=true
```

---

## Phase 1: Foundation, Database Schema & Health Spine

### Goal
Establish the Python 3.12 project layout, dependency split, idempotent PostgreSQL 16 DDL + advisory-locked initializer, SQLAlchemy 2.0 ORM models, FastAPI skeleton with `X-Served-By` middleware, `/health` probe, and the reusable `pytest` harness wired to `flagged_test`.

### Files to Create / Update
- `.env.example` — Complete documented env template.
- `.gitignore` — Confirm `.env`, `.venv`, `__pycache__/`, `.pytest_cache/`, and generated load test artifacts (`load_tests/reports/*.html`, `*.csv`, `*.json`, `load_tests/test_manifest.json`) are ignored.
- `requirements.txt` — Production packages (`fastapi`, `uvicorn[standard]`, `sqlalchemy>=2.0`, `psycopg[binary]`, `bcrypt`, `PyJWT`, `pydantic[email]`, `python-multipart`, `Pillow`, `reportlab`, `python-dotenv`).
- `requirements-dev.txt` — Test packages (`pytest`, `httpx`, `pypdf`).
- `scripts/schema.sql` — Idempotent PostgreSQL 16 DDL (`CREATE TABLE IF NOT EXISTS`, `CREATE INDEX IF NOT EXISTS`) for all 5 tables (`users`, `posts` with `GENERATED ALWAYS AS ... STORED` `search_tsv`, `attachments`, `votes`, `comments`) and all 6 indexes (`idx_posts_search_tsv` GIN + 5 B-tree/composite indexes).
- `scripts/init_db.py` — Executable CLI (`python scripts/init_db.py`) + importable `init_db(engine)` helper that acquires `pg_advisory_lock`, applies `scripts/schema.sql`, and releases the lock safely.
- `app/__init__.py`
- `app/config.py` — Typed `Settings` loader reading env vars via `python-dotenv` + `os.getenv`, with clear defaults and validation.
- `app/database.py` — Sync SQLAlchemy 2.0 `create_engine` (`pool_size=DB_POOL_SIZE`, `max_overflow=DB_MAX_OVERFLOW`, `pool_pre_ping=True`), `SessionLocal`, `Base`, and `get_db` generator dependency.
- `app/models.py` — SQLAlchemy 2.0 ORM models (`User`, `Post`, `Attachment`, `Vote`, `Comment`) matching `scripts/schema.sql` constraints, cascades, and relationships.
- `app/main.py` — FastAPI app factory/instance, lifespan hook running `init_db()` only when `AUTO_INIT_DB=true`, HTTP middleware injecting `X-Served-By: socket.gethostname()` on every response, and `GET /health` executing `SELECT 1` (`200 OK` or `503 Service Unavailable`).
- `tests/conftest.py` — Safety check asserting `TEST_DATABASE_URL` targets `flagged_test` (never dev DB), session-scoped schema init, per-test `TRUNCATE ... RESTART IDENTITY CASCADE`, `db_session` fixture, `client` (`TestClient`) fixture, and factory helpers.
- `tests/test_phase1_foundation.py`

### Implementation Checklist
- [x] Create `requirements.txt` and `requirements-dev.txt`, install into Python 3.12 `.venv`.
- [x] Write idempotent `scripts/schema.sql` matching Section 5 of `project_blueprint.md` verbatim (plus `IF NOT EXISTS`).
- [x] Implement `scripts/init_db.py` with PostgreSQL advisory locking (`pg_advisory_xact_lock(322001)`).
- [x] Implement `app/config.py`, `app/database.py`, `app/models.py`, and `app/main.py`.
- [x] Configure `tests/conftest.py` with strict test-DB isolation.

### Verification & Tests (`tests/test_phase1_foundation.py`)
| Test Case | What It Verifies |
| :--- | :--- |
| `test_init_db_idempotent` | Running `init_db()` twice back-to-back succeeds with zero errors. |
| `test_init_db_concurrent_advisory_lock` | Spawning 4 threads calling `init_db()` simultaneously completes cleanly with zero PostgreSQL DDL race errors (simulates 4 K8s Pods booting at once). |
| `test_schema_tables_and_indexes_exist` | Queries `information_schema.tables` and `pg_indexes` to verify all 5 tables and all 6 indexes (including `GIN` on `search_tsv`) exist. |
| `test_check_and_unique_constraints` | Invalid `role`, `category`, `status`, or `priority` raises `IntegrityError`; duplicate `users.email` raises `IntegrityError`; duplicate `votes(post_id, user_id)` raises `IntegrityError`; duplicate `attachments(post_id)` raises `IntegrityError`. |
| `test_foreign_key_cascades_and_set_null` | Deleting a `Post` cascades to its `Attachment`, `Vote`, and `Comment` rows; deleting a parent `Post` sets child `posts.duplicate_of_id = NULL`. |
| `test_generated_search_tsv_column` | Inserting a `Post` automatically populates `search_tsv`, and `search_tsv @@ plainto_tsquery('english', ...)` matches words across `title`, `description`, and `location`. |
| `test_health_ok_and_served_by_header` | `GET /health` returns `200`, `{ "status": "ok", "db": "connected", "host": <hostname> }`, and header `X-Served-By == socket.gethostname()`. |
| `test_health_db_failure_returns_503` | Simulating a DB error on `GET /health` returns `503 Service Unavailable` with `X-Served-By` header still present. |
| `test_config_env_overrides` | `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `BCRYPT_ROUNDS`, `MAX_UPLOAD_MB`, `AUTO_INIT_DB`, and `SHOW_DEMO_CREDENTIALS` read cleanly from env vars. |

### Verification Commands
```powershell
uv pip install -r requirements.txt -r requirements-dev.txt
python scripts/init_db.py
pytest tests/test_phase1_foundation.py -v
```

### Exit Criteria
- All 9 Phase 1 tests pass against real PostgreSQL 16 (`flagged_test`).
- `uvicorn app.main:app --host 127.0.0.1 --port 8000` boots cleanly and `GET http://127.0.0.1:8000/health` returns `200 OK` with `X-Served-By`.

---

## Phase 2: Core Backend API (Auth, Posts, Search, Votes, Comments & Photo Attachments)

### Goal
Build the complete student & public REST API: stateless JWT + `bcrypt` authentication, full-text searchable paginated feed, issue CRUD with strict anonymity & ownership rules, atomic concurrent voting, threaded comments, and in-memory `Pillow` photo processing + `BYTEA` streaming.

### Files to Create / Update
- `app/auth.py` — `hash_password`, `verify_password` (`bcrypt` with `BCRYPT_ROUNDS`), `create_access_token`, `decode_access_token` (`PyJWT` HS256), FastAPI dependencies: `get_current_user`, `get_optional_user`, `require_official`.
- `app/schemas.py` — Pydantic v2 schemas for auth (`RegisterRequest`, `LoginRequest`, `AuthResponse`, `UserPublic`), posts (`PostCreate`, `PostUpdate`, `PostSummary`, `PostDetail`, `PaginatedPostsResponse`), attachments (`AttachmentMeta`), votes (`VoteResponse`), comments (`CommentCreate`, `CommentOut`).
- `app/services/__init__.py`
- `app/services/image_service.py` — Pure in-memory (`io.BytesIO`) image pipeline:
  - Enforce raw upload size `<= MAX_UPLOAD_MB` (`413 Payload Too Large` if exceeded).
  - Validate real image format via `Pillow` (JPG/PNG/WebP; `400`/`422` for corrupt or non-image bytes).
  - Apply `ImageOps.exif_transpose()`, convert to RGB, strip all EXIF metadata by re-encoding, proportionally resize to max `1200px` on longest edge, encode as compressed WebP (or JPEG fallback), return `{data, mime_type, size_bytes, width, height}`.
- `app/routes/__init__.py`
- `app/routes/auth_routes.py`:
  - `POST /api/auth/register` — Creates synthetic `student` user (hardcodes `role = 'student'`), returns `201` `{ access_token, token_type, user }`.
  - `POST /api/auth/login` — Verifies `bcrypt` hash, returns `200` `{ access_token, token_type, user }`.
  - `GET /api/auth/me` — Returns current user profile & role.
- `app/routes/post_routes.py`:
  - `GET /api/posts` — Supports `q` (Postgres `search_tsv`), `category`, `status`, `priority`, `department`, `sort` (`top` | `newest` | `discussed`), `limit` (default `20`, max `100`), `offset` (default `0`), `include_archived` (honored **only** for officials; silently false/ignored or `403` for non-officials — explicitly ignore/filter `is_archived = FALSE` for non-officials). Returns `{ items, total, next_offset, has_more }`. Includes `has_voted` (if JWT provided) and `is_owner`.
  - `POST /api/posts` — Accepts both `multipart/form-data` (fields + optional `photo: UploadFile`) and `application/json` (no photo). Creates `Post` + optional `Attachment` atomically in one transaction. Returns `201`.
  - `GET /api/posts/{id}` — Full post detail + `attachment_url` + attachment metadata + `duplicate_of` summary + chronological `comments` list (`author_name`, `author_role`). Returns `404` for archived posts when caller is guest or student.
  - `PATCH /api/posts/{id}` — Edits `title`, `description`, `category`, `location`, `is_anonymous`. Allowed for post author only while `status == 'open'` (returns `409 Conflict` if post moved past `open`), or for any official regardless of status.
  - `DELETE /api/posts/{id}` — Hard deletes post (cascading attachments/votes/comments). Allowed for post author only while `status == 'open'` (`409` if non-`open`), or for any official regardless of status. Returns `204`.
  - `POST /api/posts/{id}/vote` — Atomic single-transaction toggle (`INSERT INTO votes ... ON CONFLICT DO NOTHING` / `DELETE` + atomic SQL `UPDATE posts SET vote_count = vote_count + 1` or `- 1`). Returns `{ voted: bool, vote_count: int }`.
  - `POST /api/posts/{id}/comments` — Inserts comment + atomic SQL `UPDATE posts SET comment_count = comment_count + 1`. Returns `201` with `author_role`.
- `app/routes/attachment_routes.py`:
  - `GET /api/attachments/{id}` — Streams `BYTEA` bytes with `Content-Type`, `Content-Length`, `ETag` (handling `If-None-Match` → `304`), and `Cache-Control`. Supports `?nocache=1` (`Cache-Control: no-store`, always returns full `200` payload for fair bandwidth benchmarks).
- Update `app/main.py` to mount all 3 routers.
- `tests/test_phase2_auth.py`
- `tests/test_phase2_posts_and_search.py`
- `tests/test_phase2_attachments.py`
- `tests/test_phase2_concurrency.py`

### Implementation Checklist
- [x] Implement `app/auth.py` and `app/routes/auth_routes.py`.
- [x] Implement `app/services/image_service.py` (strictly in-memory; verify zero temp files).
- [x] Implement `app/schemas.py` ensuring anonymous posts ALWAYS mask `author_name = "Anonymous Student"` and omit `author_id` for every caller role (guest, student, official).
- [x] Implement `app/routes/post_routes.py` with PostgreSQL `TSVECTOR` search, atomic vote toggle, atomic comment counter, and edit/delete ownership + `open`-status guards.
- [x] Implement `app/routes/attachment_routes.py` with `ETag` + `?nocache=1`.

### Verification & Tests
| Test File | Test Cases |
| :--- | :--- |
| `tests/test_phase2_auth.py` | Register happy path (`201`, bcrypt hash stored, JWT valid); privilege escalation attempt (`role="official"` in body stays `student` or `422`); duplicate email (`409`); invalid email/password (`422`); login valid (`200`) & invalid (`401`); `/api/auth/me` with valid/missing/malformed/expired token (`200` / `401`). |
| `tests/test_phase2_posts_and_search.py` | Create post via JSON & via `multipart/form-data` (guest → `401`); anonymity masking verified for guest, other student, author (`is_owner=True`), AND official (still `"Anonymous Student"`, no `author_id` leaked); `TSVECTOR` search (`q=...` across title/description/location); filters (`category`, `status`, `priority`, `department`); sorts (`top`, `newest`, `discussed`); pagination math (`total`, `next_offset`, `has_more`, `limit > 100` rejected); `PATCH` allowed for author while `open`, `409` after `open`, `403` for non-author student, `200` for official; `DELETE` hard-deletes & cascades while `open`, `409` after `open`, `403` for non-author student, `204` for official; comments increment `comment_count` and tag `author_role` (`student` vs `official`). |
| `tests/test_phase2_attachments.py` | Upload oversized `2400×1800` image with EXIF → resized proportionally `≤1200px`, EXIF stripped, valid WebP/JPEG stored in `attachments.data`; reject payload `> MAX_UPLOAD_MB` (`413`); reject fake/corrupt non-image bytes (`400`/`422`); `GET /api/attachments/{id}` returns image bytes + `Content-Type` + `ETag`; `If-None-Match` returns `304`; `?nocache=1` bypasses `304` with `Cache-Control: no-store`; missing ID returns `404`. |
| `tests/test_phase2_concurrency.py` | **Same-user race:** 20 threads hit `POST /api/posts/{id}/vote` concurrently with same JWT → zero `500`s, `COUNT(votes) <= 1`, `posts.vote_count == COUNT(votes)`. **Multi-user hot-post race:** 20 distinct users upvote simultaneously → zero `500`s, `posts.vote_count == 20 == COUNT(votes)`. **Concurrent comments:** 15 concurrent comments → `posts.comment_count == 15 == COUNT(comments)`. |

### Verification Commands
```powershell
pytest tests/test_phase1_foundation.py tests/test_phase2_*.py -v
```

### Exit Criteria
- All Phase 1 + Phase 2 tests pass (including all 3 multi-threaded concurrency tests).
- Swagger UI at `http://127.0.0.1:8000/docs` documents all Auth, Post, Vote, Comment, and Attachment endpoints cleanly.

---

## Phase 3: Official Backend API (Triage, Duplicate Linking, KPI Summary, CSV & PDF Exports)

### Goal
Implement all University Official workflows behind strict `require_official` RBAC: transactional ticket triage with cycle-free duplicate linking & auto-close behavior, live SQL KPI aggregation, uncapped streaming CSV export, and bounded in-memory `ReportLab` PDF report generation.

### Files to Create / Update
- `app/schemas.py` — Add official schemas (`TriageRequest`, `OfficialSummaryResponse`, `TrendPoint`, `TopIssueItem`).
- `app/services/report_service.py`:
  - Shared query-filter helper reused cleanly across `GET /api/posts`, `export.csv`, and `export.pdf` so exported rows always match active dashboard filters.
  - `stream_posts_csv(db, filters)` — Yields CSV header + rows lazily across **all** matching filtered posts (pure in-memory streaming; masks anonymous authors as `"Anonymous Student"`).
  - `build_status_report_pdf(db, filters, limit, host)` — Pure in-memory `io.BytesIO` `ReportLab` document containing:
    - Report title (*Flagged — Campus Issue Status Report*), UTC timestamp, active filter summary, and `Served by: <hostname>`.
    - KPI summary table aggregated over **100% of matching filtered rows** (total matched, breakdown by status & priority).
    - Top filtered issues table sorted by `vote_count DESC, created_at DESC`, capped at `limit` (default `100`, max `500`), masking anonymous authors as `"Anonymous Student"`.
- `app/routes/official_routes.py`:
  - `PATCH /api/official/posts/{id}/triage` (`require_official`):
    - Partial updates to `status`, `priority`, `assigned_department`, `duplicate_of_id`, `official_note`, `is_archived`.
    - Duplicate validation when `duplicate_of_id` is non-null: target exists (`404`/`422`), target is not archived (`422`), target != self (`422`), walk parent pointers to reject any transitive cycle (`A → B → A`, `422`).
    - **Auto-close rule:** when `duplicate_of_id` is set to a valid post ID and `status` is NOT explicitly provided in the request payload, automatically set `status = 'closed'`.
    - Allow explicitly clearing `duplicate_of_id: null`.
  - `GET /api/official/summary` (`require_official`):
    - Live SQL aggregations (excluding archived posts): counts by `status`, `category`, `assigned_department`, `priority`, `fixed_this_week` (updated/fixed within last 7 days), `urgent_unassigned` (`priority = 'urgent'` & `assigned_department IS NULL` & unresolved), top 10 unresolved highest-voted issues, and 7-day daily issue creation trend.
  - `GET /api/official/export.csv` (`require_official`):
    - Accepts same filters as `GET /api/posts` (`q`, `category`, `status`, `priority`, `department`, `include_archived`). Returns `StreamingResponse` (`text/csv`, `Content-Disposition: attachment; filename="flagged_issues.csv"`).
  - `GET /api/official/export.pdf` (`require_official`):
    - Accepts same filters + `limit` (`1..500`, default `100`). Returns `Response` (`application/pdf`, `Content-Disposition: attachment; filename="flagged_report.pdf"`).
- Register `official_routes` in `app/main.py`.
- `tests/test_phase3_official.py`

### Implementation Checklist
- [x] Extract shared post-filtering query builder so feed, CSV export, and PDF export never drift.
- [x] Implement `PATCH /api/official/posts/{id}/triage` with cycle detection and duplicate auto-close rule.
- [x] Implement `GET /api/official/summary` using efficient SQL `GROUP BY` aggregations (not loading all rows into Python).
- [x] Implement `app/services/report_service.py` (uncapped CSV streaming + ReportLab in-memory PDF with 100-row default / 500-row max table cap).
- [x] Verify anonymity masking inside both CSV and PDF outputs.

### Verification & Tests (`tests/test_phase3_official.py`)
| Test Case | What It Verifies |
| :--- | :--- |
| `test_official_endpoints_rbac` | Guests receive `401` and Students receive `403` on all 4 `/api/official/*` endpoints. |
| `test_triage_partial_updates_and_enum_validation` | Updating any subset of `status`, `priority`, `assigned_department`, `official_note`, `is_archived` persists cleanly; invalid enum values return `422`. |
| `test_duplicate_linking_auto_closes_by_default` | Setting `duplicate_of_id` without `status` sets `duplicate_of_id` AND automatically sets `status = 'closed'`; `GET /api/posts/{id}` exposes linked `duplicate_of` summary. |
| `test_duplicate_linking_respects_explicit_status` | Setting `duplicate_of_id` alongside `status = 'under_review'` keeps `status = 'under_review'`. |
| `test_duplicate_linking_validation_and_cycles` | Rejects self-link (`422`), 2-node cycle `A→B→A` (`422`), 3-node cycle `A→B→C→A` (`422`), archived target (`422`), and non-existent target (`404`/`422`); clearing `duplicate_of_id: null` succeeds. |
| `test_archiving_hides_from_public_and_students` | Triage `is_archived=true` hides post from `GET /api/posts` and `GET /api/posts/{id}` for guests/students, while visible to officials with `include_archived=true`. |
| `test_official_summary_kpis` | Seeds a known mix of statuses, departments, priorities, dates, and votes; asserts exact `status`, `category`, `assigned_department`, `priority`, `fixed_this_week`, `urgent_unassigned`, top-10 unresolved order, and 7-day trend totals. |
| `test_export_csv_filtering_uncapped_and_anonymity` | Creates >120 posts (including anonymous posts & mixed categories); asserts `export.csv` streams all matching rows uncapped, respects filters (`category`, `status`), parses cleanly with `csv.DictReader`, and masks anonymous authors as `"Anonymous Student"`. |
| `test_export_pdf_structure_cap_and_anonymity` | Creates >120 posts; asserts `export.pdf` returns `%PDF-` bytes, parses via `pypdf.PdfReader`, includes report title, serving hostname, full KPI total across ALL >120 matching rows, caps detail table to 100 rows by default, honors `?limit=15`, rejects `?limit=501` (`422`), masks anonymous authors, and writes zero temp files to disk. |

### Verification Commands
```powershell
pytest tests/test_phase1_foundation.py tests/test_phase2_*.py tests/test_phase3_official.py -v
```

### Exit Criteria
- All Phase 1–3 automated tests pass with zero warnings/leaks.
- Full backend REST API matches 100% of Section 6 of `project_blueprint.md` plus all confirmed edge-case rules.

---

## Phase 4: Full Frontend UI (Auth, Student Feed/Detail/Modal, Official Dashboard & Offline Fallback)

### Goal
Build the complete zero-build-step Vanilla JS (ES Modules) + HTML5 + Tailwind CDN UI with local `fallback.css` offline safety net, served directly by FastAPI on clean URLs (`/`, `/posts/{id}`, `/official`, `/auth`).

### Files to Create / Update
- Update `app/main.py`:
  - Mount `/static` (`StaticFiles(directory="static")`).
  - Add page routes: `GET /` → `static/index.html`, `GET /posts/{post_id}` → `static/index.html`, `GET /official` → `static/official.html`, `GET /auth` → `static/auth.html`.
  - Add lightweight `GET /api/config` returning `{ "show_demo_credentials": bool, "max_upload_mb": int }`.
- `static/fallback.css` — Self-contained offline-safe stylesheet (grid/flex layout, navbar, cards, status/priority/department badges, buttons, modal overlay, compact responsive table, callout banners) so the app remains polished if Tailwind CDN is offline during a campus demo.
- `static/js/api.js` — Shared ES module:
  - `apiFetch(path, options)` automatically attaching `Authorization: Bearer <token>`, capturing `X-Served-By` from every response to update `#served-by-host`, and handling `401` token cleanup.
  - Auth state helpers (`getToken`, `getUser`, `setSession`, `clearSession`, `syncCurrentUser`).
  - Authenticated binary download helper (`downloadProtectedFile(url, filename)`) for CSV & PDF exports.
  - Shared UI formatters (status/priority/category labels & badge colors, relative timestamps, HTML escaping to prevent XSS!).
- `static/auth.html` — Tab toggle between **Student Login / Register** and **University Official Login**, plus the `"Synthetic Demo Credentials"` helper card conditionally rendered based on `GET /api/config` (`show_demo_credentials`).
- `static/index.html` + `static/js/feed.js`:
  - Top bar: brand logo, **"+ Report Issue"** CTA, **Official Dashboard** link (visible only when `role === 'official'`), user pill + Login/Logout.
  - Filter bar: debounced keyword search, Category pills, Status dropdown, Sort selector (*Most Upvoted*, *Newest*, *Most Discussed*).
  - Feed stream: loads 20 posts/batch with `IntersectionObserver` infinite scroll + fallback **"Load More"** button; renders author name (or `Anonymous Student`), timestamp, location tag, status/priority badges, duplicate banner, lazy-loaded photo (`/api/attachments/{id}`), live upvote button + count, comment count link, and `Edit / Delete` buttons only when `is_owner && status === 'open'`.
  - Post Detail view: triggered via clean URL `/posts/{id}` (both on direct page load/refresh and via `history.pushState` card clicks); full description, full-size photo lightbox/viewer, assigned department badge, green official resolution note callout when `Fixed`, clickable duplicate link banner, upvote toggle, and chronological comment thread distinguishing **University Official** replies with an `"Official"` badge.
  - Submit / Edit Issue Modal: title, description, category, location, **"Post Anonymously"** checkbox, and JPG/PNG/WebP `≤ MAX_UPLOAD_MB` photo dropzone with client-side preview & size check.
  - Observability footer pill: `Served by: <hostname>`.
- `static/official.html` + `static/js/official.js`:
  - Role guard on load (redirects unauthenticated/student users to `/auth` or renders Access Denied; API also enforces `403`).
  - Top KPI cards (`Total Open`, `In Progress`, `Fixed This Week`, `Urgent Unassigned`) + compact visual bar breakdown by Category & Department.
  - Action Bar: **"Export CSV"** and **"Generate PDF Report"** buttons passing all active filters via `downloadProtectedFile`.
  - Multi-Filter Bar: Search, Status, Category, Assigned Department, Priority, Include Archived toggle, Sort.
  - Compact Paginated Table (25 rows/page): inline controls to update Status, Priority, Assigned Department, Duplicate Issue ID, Official Resolution Note, Archive toggle, and Hard Delete with confirmation.
  - Observability footer pill: `Served by: <hostname>`.
- `tests/test_phase4_ui_routes.py`

### Implementation Checklist
- [x] Add HTML page routes, `/static` mount, and `GET /api/config` to `app/main.py`.
- [x] Build `static/fallback.css` and `static/js/api.js` (with strict HTML escaping for all user-supplied text).
- [x] Build `static/auth.html`.
- [x] Build `static/index.html` and `static/js/feed.js` (feed + infinite scroll + Post Detail `/posts/{id}` + Submit/Edit modal).
- [x] Build `static/official.html` and `static/js/official.js` (KPIs + category/department bars + inline triage table + filtered CSV/PDF export downloads).

### Automated Verification (`tests/test_phase4_ui_routes.py`)
| Test Case | What It Verifies |
| :--- | :--- |
| `test_html_page_routes_return_200` | `GET /`, `GET /posts/123`, `GET /official`, and `GET /auth` all return `200 OK`, `text/html`, and `X-Served-By`. |
| `test_static_assets_served` | `/static/fallback.css`, `/static/js/api.js`, `/static/js/feed.js`, and `/static/js/official.js` return `200 OK` with expected MIME types. |
| `test_html_references_offline_fallback_and_scripts` | Every HTML file links `/static/fallback.css` and its corresponding ES module script cleanly (no dead asset URLs). |
| `test_api_config_endpoint` | `GET /api/config` returns `show_demo_credentials` and `max_upload_mb` matching configured env vars. |

### Structured Manual Browser QA Checklist (Phase 4 Gate)
Start the server (`uvicorn app.main:app --reload`) and verify every box in a browser:
- [ ] **Auth Flow:** Register a new synthetic student on `/auth`, confirm redirect to `/` with user pill; log out; log back in; verify Official Login works and shows the "Official Dashboard" nav link only for officials.
- [ ] **Demo Credentials Toggle:** Confirm the demo credentials helper card appears when `SHOW_DEMO_CREDENTIALS=true` and disappears when set to `false`.
- [ ] **Submit & Photo Preview:** Submit an issue with a JPG/PNG photo via modal; confirm client-side preview renders, upload succeeds, and lazy-loaded photo appears on the feed card.
- [ ] **Anonymous Posting:** Submit an anonymous issue; verify card shows `Anonymous Student`, author still sees `Edit / Delete` while `open`, and logging in as an Official STILL shows `Anonymous Student` (no author leak).
- [ ] **Feed Interactions:** Test keyword search, category pills, status filter, sort dropdowns (*Most Upvoted*, *Newest*, *Most Discussed*), upvote toggle persistence across page reload, and infinite scroll / "Load More" pagination.
- [ ] **Post Detail Deep-Linking:** Click into a post (`/posts/{id}`), hit browser refresh (`F5`), confirm page reloads directly into that post detail view with full photo, student comments, highlighted `"Official"` comment badges, green resolution note callout (`Fixed`), and clickable duplicate parent link.
- [ ] **Student Edit/Delete Guard:** Edit and delete an `open` post successfully; verify once an Official moves another post to `In Progress`, `Edit / Delete` controls disappear for the student.
- [ ] **Official Triage & Exports:** Visit `/official` as a student → blocked/redirected. Visit as an official → KPI cards & category/department bars populate; change Status, Priority, Department, Official Note, and Duplicate ID inline (confirm duplicate auto-sets `closed`); reload page to confirm persistence; click **Export CSV** and **Generate PDF Report** with an active filter and open both downloaded files to verify filtered content.
- [ ] **Offline Demo Safety Net:** In Browser DevTools → Network tab, block `cdn.tailwindcss.com` and reload `/`, `/posts/{id}`, `/official`, and `/auth` → verify `fallback.css` keeps the UI clean, readable, and fully usable.
- [ ] **Observability Pill:** Confirm footer shows `Served by: <your-hostname>` matching the `X-Served-By` HTTP response header.

### Verification Commands
```powershell
pytest tests/test_phase1_foundation.py tests/test_phase2_*.py tests/test_phase3_official.py tests/test_phase4_ui_routes.py -v
```

### Exit Criteria
- All Phase 1–4 `pytest` tests pass.
- All 10 items in the Manual Browser QA Checklist pass (including offline CDN-blocked check).

---

## Phase 5: Deterministic Synthetic Seeder (`scripts/seed.py`)

### Goal
Build the fast, deterministic synthetic data seeder (`SEED = 322`) so every deployment stage (VM, Docker, K8s, Hybrid) benchmarks the exact same realistic 10,000-post campus dataset and auto-generates `load_tests/test_manifest.json` for zero-edit Locust & k6 execution.

### Files to Create / Update
- `scripts/seed.py`:
  - Fixed deterministic RNG (`SEED = 322`).
  - CLI arguments:
    - `--reset` — Truncates all 5 tables (`RESTART IDENTITY CASCADE`) cleanly before seeding.
    - `--small` — Fast scaled dataset for dev & `pytest` (`50` students, `5` officials, `500` posts, `50` Pillow photos, `2,500` votes, `1,000` comments).
    - Default (full benchmark dataset): `200` students (`student_001@campus.test`…`student_200@campus.test`), `5` department officials (`official_it@campus.test`, `official_facilities@campus.test`, `official_affairs@campus.test`, `official_academics@campus.test`, `official_services@campus.test`), `10,000` posts (~15% anonymous, ~5% valid non-cyclic linked duplicates, realistic campus buildings/labs/halls/categories/statuses/priorities/departments across the last 30 days), `1,000` programmatic `Pillow` photos (`1000×700`, ~100–180 KB JPEG/WebP mock campus issue cards), `50,000` upvotes using a Zipf/hot-post distribution (top 50 issues reach ~150–200 votes), `20,000` student + official comments.
    - `--manifest-path` (default `load_tests/test_manifest.json`) — Writes valid synthetic credentials (`student_password`, `official_password`, sample student emails, official emails), top 50 `hot_post_ids`, sample `post_ids`, and `attachment_ids`.
  - Performance optimizations: pre-hash synthetic student & official passwords once with `bcrypt`, use efficient batch inserts / `psycopg` `COPY`, and sync `posts.vote_count` & `posts.comment_count` cleanly in SQL after bulk inserts so counts are guaranteed exact.
- `tests/test_phase5_seeder.py`

### Implementation Checklist
- [ ] Implement deterministic entity generators with `random.Random(322)`.
- [ ] Implement fast programmatic `Pillow` mock photo generator (1000×700 textured/labeled campus cards, ~100–180 KB each, zero copyrighted or external assets).
- [ ] Ensure duplicate links never self-reference, never cycle, and target non-archived posts.
- [ ] Implement bulk loading + SQL counter sync (`vote_count`, `comment_count`) so full 10k seed finishes quickly (~10–30s).
- [ ] Implement `test_manifest.json` export with `--manifest-path` override for test isolation.

### Verification & Tests (`tests/test_phase5_seeder.py` + Full 10k Seed Check)
| Verification | What It Verifies |
| :--- | :--- |
| `test_small_seed_exact_counts` | Running `seed.py --small --reset` against `flagged_test` creates exact expected counts across all 5 tables. |
| `test_small_seed_determinism` | Running `--small --reset` twice produces identical row counts, identical first/last post titles, identical top-10 hot post IDs & vote counts, and byte-identical `test_manifest.json`. |
| `test_counter_and_duplicate_invariants` | SQL audit confirms `0` posts where `vote_count != COUNT(votes)` or `comment_count != COUNT(comments)`, ~15% anonymous, ~5% valid non-cyclic `duplicate_of_id` links, and `0` self-links. |
| `test_seeded_attachments_valid_images` | Sample seeded `attachments.data` rows open cleanly with `Pillow` and match stored `width`, `height`, `size_bytes`, and `mime_type`. |
| `test_manifest_credentials_and_ids_work_against_api` | Student & official credentials from `test_manifest.json` log in via `POST /api/auth/login` (`200`), and manifest hot post IDs & attachment IDs return `200` via API. |
| **Full 10k Benchmark CLI Verification** | Run `python scripts/seed.py --reset` against dev `flagged` DB; verify `205` users, `10,000` posts, `1,000` attachments, `50,000` votes, `20,000` comments, Zipf hot-post distribution (top 50 posts ≈ 150–200 votes), `EXPLAIN ANALYZE` uses `idx_posts_search_tsv` GIN index, and `load_tests/test_manifest.json` is generated. |

### Verification Commands
```powershell
# 1. Automated pytest seeder suite (against flagged_test)
pytest tests/test_phase5_seeder.py -v

# 2. Full 10,000-post benchmark seed verification (against local dev flagged DB)
python scripts/seed.py --reset
docker exec -it flagged-pg16 psql -U flagged_user -d flagged -c "
  SELECT 'users' AS tbl, COUNT(*) FROM users
  UNION ALL SELECT 'posts', COUNT(*) FROM posts
  UNION ALL SELECT 'attachments', COUNT(*) FROM attachments
  UNION ALL SELECT 'votes', COUNT(*) FROM votes
  UNION ALL SELECT 'comments', COUNT(*) FROM comments;
"
docker exec -it flagged-pg16 psql -U flagged_user -d flagged -c "
  EXPLAIN ANALYZE SELECT id, title FROM posts
  WHERE is_archived = FALSE AND search_tsv @@ plainto_tsquery('english', 'wifi')
  ORDER BY vote_count DESC LIMIT 20;
"
```

### Exit Criteria
- All Phase 5 `pytest` tests pass.
- Full 10,000-post seed completes cleanly, passes row-count & GIN index verification, and populates `load_tests/test_manifest.json`.

---

## Phase 6: Load-Testing Suite (Locust + 5 k6 Benchmark Scenarios)

### Goal
Implement the complete Locust user-simulation suite and all 5 targeted k6 benchmark scripts (`01`–`05`) driven automatically by `load_tests/test_manifest.json`, ready to capture comparable HTML, CSV, and JSON reports across Stages 1–4.

### Files to Create / Update
- `load_tests/requirements-test.txt` — `locust`
- `load_tests/reports/.gitkeep`
- `load_tests/locustfile.py`:
  - Auto-loads `load_tests/test_manifest.json`.
  - **`StudentBrowserUser` (weight 5):** feed page 1 (`offset=0`), page 2 (`offset=20`), 3 visible photo attachments (`GET /api/attachments/{id}`), random keyword + category search, 1 post detail view.
  - **`StudentEngagedUser` (weight 3):** `on_start` login via `POST /api/auth/login` (`bcrypt`), toggle upvotes on 2 hot posts, add comment, occasional new issue with ~800 KB in-memory synthetic JPEG/PNG photo upload (`POST /api/posts`).
  - **`UniversityOfficialUser` (weight 1):** `on_start` official login, `GET /api/official/summary`, filtered triage query, update post status/priority via `PATCH /api/official/posts/{id}/triage`, periodic `GET /api/official/export.pdf` & `export.csv`.
- `load_tests/k6/01_baseline.js` — Baseline sanity (`5 VUs`, `30s`): Feed, Post Detail, `/health` + p95 thresholds.
- `load_tests/k6/02_outage_spike.js` — Campus outage spike (`10 VUs 15s → 250 VUs 25s → 10 VUs 15s`): `POST /api/auth/login` + `POST /api/posts/{hot_id}/vote`.
- `load_tests/k6/03_cpu_scaling.js` — CPU scaling showdown (`40 VUs`, `60s`): `GET /api/official/export.pdf` + `POST /api/posts` with synthetic photo upload.
- `load_tests/k6/04_photo_feed.js` — Photo feed bandwidth (`80 VUs`, `45s`): `GET /api/posts?limit=20` + `GET /api/attachments/{id}?nocache=1`.
- `load_tests/k6/05_failover.js` — Mid-traffic failover (`20 req/s` constant arrival rate for `60s`): mixed feed + authenticated upvotes, tracking custom `http_5xx` count and downtime duration.
  - *Smoke-Mode Hook:* All 5 k6 scripts honor `-e SMOKE=1` (scaling VUs/duration down to ~2–5 VUs for 10s) so local verification is fast without altering benchmark defaults!
- `tests/test_phase6_load_suite.py`

### Implementation Checklist
- [ ] Install Locust (`uv pip install -r load_tests/requirements-test.txt`).
- [ ] Build `load_tests/locustfile.py` with all 3 weighted personas reading `test_manifest.json`.
- [ ] Build all 5 k6 scripts (`01_baseline.js` through `05_failover.js`) with `BASE_URL`, `SMOKE=1` override, `test_manifest.json` loading, and explicit threshold checks.
- [ ] Write `tests/test_phase6_load_suite.py` to validate manifest integrity, Locust persona definitions/weights, and k6 script presence.

### Verification & Tests
1. **Automated Suite (`tests/test_phase6_load_suite.py`):**
   - Verifies `load_tests/locustfile.py` imports cleanly and defines `StudentBrowserUser` (weight 5), `StudentEngagedUser` (weight 3), and `UniversityOfficialUser` (weight 1).
   - Verifies all 5 `load_tests/k6/0*.js` files exist, load `test_manifest.json`, and read `BASE_URL`.
2. **Locust Headless Smoke Run** (with local Uvicorn running on port `8000` against 10k-seeded `flagged` DB):
   ```powershell
   locust -f load_tests/locustfile.py `
     --host http://127.0.0.1:8000 `
     --headless -u 10 -r 5 -t 15s `
     --html load_tests/reports/smoke_locust.html `
     --csv load_tests/reports/smoke_locust
   ```
   - **Pass Criteria:** `0%` failure rate; `smoke_locust.html`, `smoke_locust_stats.csv`, and `smoke_locust_stats_history.csv` are generated and non-empty.
3. **k6 Smoke Runs via Docker `grafana/k6`** (with Uvicorn bound to `0.0.0.0:8000` so containers reach it via `host.docker.internal:8000`):
   ```powershell
   # Repeat for 01_baseline.js, 02_outage_spike.js, 03_cpu_scaling.js, 04_photo_feed.js
   docker run --rm -v "${PWD}/load_tests:/load_tests" grafana/k6 run `
     -e BASE_URL=http://host.docker.internal:8000 `
     -e SMOKE=1 `
     --summary-export=/load_tests/reports/smoke_01_baseline.json `
     /load_tests/k6/01_baseline.js

   # Scenario 5 failover smoke: start 05_failover.js, stop & restart Uvicorn mid-run to verify 5xx & recovery capture
   docker run --rm -v "${PWD}/load_tests:/load_tests" grafana/k6 run `
     -e BASE_URL=http://host.docker.internal:8000 `
     -e SMOKE=1 `
     --summary-export=/load_tests/reports/smoke_05_failover.json `
     /load_tests/k6/05_failover.js
   ```
   *(Alternative if native `k6` is installed later: `k6 run -e BASE_URL=http://127.0.0.1:8000 -e SMOKE=1 --summary-export=load_tests/reports/smoke_01_baseline.json load_tests/k6/01_baseline.js`.)*
   - **Pass Criteria:** Scenarios `01`–`04` pass all checks with `0%` unexpected errors and emit valid JSON summaries; Scenario `05` cleanly records the simulated outage window and recovery without crashing.
4. **Final End-to-End Regression & Docker/K8s Readiness Audit:**
   ```powershell
   # Full test suite green
   pytest -v

   # Verify clean production-only requirements.txt (no pytest/locust) & no untracked temp files or .env
   git status
   ```

### Exit Criteria
- Full `pytest -v` passes 100% across Phases 1–6.
- Locust headless smoke test produces HTML + CSV reports with `0%` failures.
- All 5 k6 scripts execute cleanly in smoke mode and emit JSON summaries.
- Zero runtime files written to app directories; `.env` is gitignored; `requirements.txt` is strictly production-only; application is ready for manual Stages 1–4 deployment (VM → Docker → Kubernetes → Hybrid).

---

## 4. Phase Progress Tracker

| Phase | Name | Primary Verification Gate | Status |
| :---: | :--- | :--- | :---: |
| **1** | Foundation, DB Schema & Health Spine | `pytest tests/test_phase1_foundation.py -v` + `/health` | Done |
| **2** | Core Backend API (Auth, Posts, Search, Votes, Comments, Photos) | `pytest tests/test_phase2_*.py -v` (incl. concurrency) | Pending |
| **3** | Official Backend API (Triage, Duplicates, KPIs, CSV & PDF) | `pytest tests/test_phase3_official.py -v` | Pending |
| **4** | Full Frontend UI & Offline Fallback | `pytest tests/test_phase4_ui_routes.py -v` + 10-item Browser QA | Pending |
| **5** | Deterministic Synthetic Seeder (`seed.py`) | `pytest tests/test_phase5_seeder.py -v` + full 10k seed audit | Pending |
| **6** | Load-Testing Suite (Locust + 5 k6 Scenarios) | `pytest -v` + Locust & k6 smoke runs + Readiness Audit | Pending |
