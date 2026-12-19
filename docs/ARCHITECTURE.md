# Flagged — Codebase Architecture Guide (Express MVC Mental Model)

> **Related Docs:** [`README.md`](../README.md) · [`docs/SETUP.md`](./SETUP.md) · [`project_blueprint.md`](../project_blueprint.md) · [`docs/PLAN.md`](./PLAN.md)

This guide explains how **Flagged** is structured, what every file does, and how requests move through the codebase — mapped directly to the **Express MVC** pattern.

---

## 1. The Pattern Used Here

Flagged uses a **Layered Architecture (Routes → Services → Models)** built on FastAPI + SQLAlchemy 2.0 + PostgreSQL 16.

Compared to a classic Express MVC app, there are only **four structural differences**:

1. **Routes + Controllers are merged:** Each file in `app/routes/` defines both the URL endpoints and their handler logic.
2. **Express middleware (`req.user`, `req.db`) becomes `Depends(...)`:** Functions declared in route parameters run automatically *before* the handler, inject their return values, and clean up *after* the response finishes.
3. **Models are split into two layers:**
   - [`app/models.py`](../app/models.py) defines **database tables & ORM relationships** (SQLAlchemy).
   - [`app/schemas.py`](../app/schemas.py) defines **API request validation & response JSON shapes** (Pydantic v2 — like Zod/Joi + DTO serializers).
4. **Views are client-side:** Instead of server-rendered templates (EJS/Pug), FastAPI serves 3 static HTML shells plus Vanilla ES Module JavaScript in `static/` that talk to the `/api/*` JSON endpoints.

---

## 2. Express MVC → Flagged Mapping

| Express MVC Concept | Flagged Equivalent | Purpose |
| :--- | :--- | :--- |
| `app.js` / `server.js` | [`app/main.py`](../app/main.py) | App factory (`create_app`), middleware, startup hook, static/HTML routes, router mounting |
| `config/env.js` | [`app/config.py`](../app/config.py) | Loads `.env` and validates all runtime env vars into a frozen `Settings` dataclass at boot |
| `config/db.js` | [`app/database.py`](../app/database.py) | SQLAlchemy connection pool + per-request `get_db()` dependency |
| `migrations/` / SQL DDL | [`scripts/schema.sql`](../scripts/schema.sql), [`scripts/init_db.py`](../scripts/init_db.py) | Idempotent PostgreSQL 16 DDL + advisory-locked schema initializer |
| `seeds/` | [`scripts/seed.py`](../scripts/seed.py) | Realistic campus data seeder (`28` students, `5` officials, `50` curated posts + cached photos) + `test_manifest.json` export |
| `models/*.js` | [`app/models.py`](../app/models.py) | SQLAlchemy ORM models and allowed enums mirroring `schema.sql` |
| `validators/` + DTOs | [`app/schemas.py`](../app/schemas.py) | Pydantic v2 input validation, response serialization, and anonymity masking |
| `middleware/auth.js` | [`app/auth.py`](../app/auth.py) | `bcrypt` hashing, HS256 JWT sign/verify, and auth/RBAC `Depends(...)` guards |
| `routes/` + `controllers/` | `app/routes/*.py` | Domain-grouped HTTP endpoints and request orchestration |
| `services/` | `app/services/*.py` | Heavy non-HTTP work (Pillow image resizing, SQL KPI aggregations, CSV/PDF reports) |
| `public/` + `views/` | `static/` | 3 HTML pages + Vanilla JS ES Modules (`api.js`, `feed.js`, `official.js`) + `fallback.css` |
| `tests/` (Jest + Supertest) | `tests/` | `pytest` + FastAPI `TestClient` against an isolated PostgreSQL DB (`flagged_test`) |

---

## 3. Core FastAPI Concept: `Depends(...)` (Replacing Express Middleware)

In **Express**, middleware mutates `req` before calling `next()`:

```js
router.get('/me', attachDb, requireAuth, (req, res) => {
  res.json(req.user);
});
```

In **FastAPI**, dependencies are declared as typed function parameters:

```python
@router.get("/me", response_model=UserPublic)
def get_me(current_user: User = Depends(get_current_user)) -> UserPublic:
    return UserPublic.model_validate(current_user)
```

When a request hits `GET /api/auth/me`:

1. FastAPI inspects `Depends(get_current_user)` and resolves its sub-dependencies (`bearer_scheme`, `get_db`, `get_settings`).
2. `get_db()` checks out a DB session from the pool; `get_current_user()` verifies the `Authorization: Bearer <token>` header and fetches the `User` row.
3. The handler runs with the resolved `current_user`.
4. `response_model=UserPublic` filters out internal fields (such as `password_hash`) and serializes the output to JSON.
5. `get_db()`'s `finally: db.close()` runs automatically after the response is sent, returning the DB connection to the pool.

> **Why are routes `def` instead of `async def`?**
> SQLAlchemy, `bcrypt`, `Pillow`, and `ReportLab` are synchronous libraries. FastAPI automatically executes plain `def` route handlers in a worker thread pool so blocking database/CPU work doesn't stall the ASGI event loop.

---

## 4. Folder & File Breakdown

```text
Flagged/
├── app/
│   ├── main.py                     # App factory, middleware, /health, /api/config, HTML routes
│   ├── config.py                   # Strict .env / environment variable loader
│   ├── database.py                 # SQLAlchemy engine, pool, get_db dependency
│   ├── models.py                   # PostgreSQL ORM models & domain enums
│   ├── schemas.py                  # Pydantic v2 request/response schemas & anonymity masking
│   ├── auth.py                     # bcrypt, JWT helpers, auth & official RBAC guards
│   ├── routes/
│   │   ├── auth_routes.py          # /api/auth/register, /login, /me
│   │   ├── post_routes.py          # /api/posts CRUD, feed search, /vote, /comments
│   │   ├── attachment_routes.py    # /api/attachments/{id} streaming + ETag/?nocache=1
│   │   ├── official_routes.py      # /api/official triage, KPI summary, CSV & PDF exports
│   │   ├── _post_helpers.py        # Shared filter params & post-detail DB query helper
│   │   └── _multipart.py           # Pure in-memory multipart upload parser (zero disk spooling)
│   └── services/
│       ├── image_service.py        # In-memory Pillow validation, EXIF strip, resize, WebP/JPEG
│       └── report_service.py       # Shared PostFilters, KPI SQL, streaming CSV, ReportLab PDF
├── docs/
│   ├── SETUP.md                    # Local .env, PostgreSQL user/DB creation, seeding & run guide
│   ├── ARCHITECTURE.md             # Codebase guide (this file)
│   └── PLAN.md                     # Phased implementation & verification plan
├── scripts/
│   ├── schema.sql                  # Single source of truth PostgreSQL 16 DDL + indexes
│   ├── init_db.py                  # Advisory-locked idempotent schema runner
│   └── seed.py                     # Realistic campus seeder (50 curated posts + cached photos)
├── static/
│   ├── index.html                  # Student feed + post detail + submit/edit modal
│   ├── official.html               # University official triage dashboard
│   ├── auth.html                   # Unified Sign In / Student Register page
│   ├── fallback.css                # Offline-safe CSS backup if Tailwind CDN is blocked
│   └── js/
│       ├── api.js                  # Shared fetch wrapper, JWT, multi-status filter, X-Served-By, XSS escape
│       ├── feed.js                 # Infinite scroll feed, filters, detail view, modal, voting
│       └── official.js             # KPI bars, paginated triage table, CSV/PDF downloads
└── tests/
    ├── conftest.py                 # flagged_test safety guard, per-test DB reset, TestClient
    ├── test_phase1_foundation.py   # Schema, advisory locks, config validation, /health
    ├── test_phase2_auth.py         # Register, login, JWT validation, role guards
    ├── test_phase2_posts_and_search.py  # CRUD, TSVECTOR search, anonymity, permissions
    ├── test_phase2_attachments.py  # EXIF transpose/strip, size limits, zero temp files, ETag
    ├── test_phase2_concurrency.py  # Multi-threaded vote & comment race tests
    ├── test_phase3_official.py     # Official RBAC, duplicate cycle races, KPIs, CSV & PDF
    ├── test_phase4_ui_routes.py    # HTML shells, static assets, /api/config
    └── test_phase5_seeder.py       # --small determinism, DB invariants, Pillow images, manifest API checks
```

### A. Boot, Config & Database Foundation

- **[`app/main.py`](../app/main.py)** — Builds and wires the FastAPI app via `create_app()`:
  - `ServedByHeaderMiddleware`: pure ASGI middleware (equivalent to `app.use(...)`) that attaches `X-Served-By: <hostname>` to every HTTP response, including streaming downloads and `500` errors.
  - `lifespan`: startup/shutdown lifecycle hook; runs `init_db()` on boot only when `AUTO_INIT_DB=true`.
  - Global exception handler returning plain-text `500 Internal Server Error` with `X-Served-By`.
  - Built-in endpoints: `GET /health` (`SELECT 1` → `200` / `503`), `GET /api/config` (`show_demo_credentials`, `max_upload_mb`), HTML page routes (`/`, `/posts/{post_id}`, `/official`, `/auth`), `/static` file mount, and `include_router(...)` for all 4 API routers.
- **[`app/config.py`](../app/config.py)** — Reads `.env` (`load_dotenv(override=False)`) and parses/validates all config values (`DATABASE_URL`, `JWT_SECRET`, `JWT_EXPIRE_MINUTES`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `BCRYPT_ROUNDS`, `MAX_UPLOAD_MB`, `APP_PORT`, `AUTO_INIT_DB`, `SHOW_DEMO_CREDENTIALS`) into a frozen `Settings` dataclass. Fails fast on missing secrets or out-of-range values (`AUTO_INIT_DB` defaults to `false` in code, while `.env.example` sets `true`).
- **[`app/database.py`](../app/database.py)** — Creates the pooled SQLAlchemy engine (`pool_pre_ping=True`, `connect_args={"options": "-c timezone=UTC"}` to standardize DB sessions to UTC), non-autocommitting `SessionLocal` factory, ORM `Base`, and `get_db()` request dependency.
- **[`scripts/schema.sql`](../scripts/schema.sql)** — Idempotent (`IF NOT EXISTS`) PostgreSQL 16 DDL defining 5 tables (`users`, `posts`, `attachments`, `votes`, `comments`), `CHECK` / `UNIQUE` / `ON DELETE CASCADE` constraints, the generated full-text column `posts.search_tsv`, and 6 indexes (including `GIN` on `search_tsv`).
- **[`scripts/init_db.py`](../scripts/init_db.py)** — Runs `schema.sql` inside `pg_advisory_xact_lock(322001)` so multiple replicas booting simultaneously serialize cleanly without DDL race errors. Usable both from CLI (`python scripts/init_db.py`) and from `app/main.py`.
- **[`scripts/seed.py`](../scripts/seed.py)** — Realistic campus data seeder (`SEED = 322`) loading `28` believable students, `5` officials, `50` curated campus-issue posts (phrased to match `department_model.joblib`'s training style), `675` deterministic votes, `73` comments, and `50` Wikimedia Commons photos (downloaded concurrently, resized/EXIF-stripped via `process_image_bytes()`, cached in gitignored `.cache/seed_photos/`, and skipped gracefully if a URL fails so the post is still inserted). Supports `--reset`, `--manifest-path`, and `--cache-dir`. Bulk-loads rows via `psycopg` `COPY` (binary `COPY` for `attachments`), syncs `vote_count`/`comment_count` in SQL, runs `VACUUM ANALYZE`, and writes `load_tests/test_manifest.json` (gitignored).

### B. Database Models vs. API Schemas

- **[`app/models.py`](../app/models.py)** — SQLAlchemy 2.0 ORM classes (`User`, `Post`, `Attachment`, `Vote`, `Comment`) and string enums (`UserRole`, `PostCategory`, `PostStatus`, `PostPriority`, `AssignedDepartment`). Used strictly for database queries and relationships — never serialized straight to HTTP responses.
- **[`app/schemas.py`](../app/schemas.py)** — Pydantic v2 contracts for all API input and output:
  - **Input validation:** trims whitespace, enforces length bounds and enums, normalizes emails to lowercase, enforces bcrypt's 72-byte UTF-8 password limit, and rejects explicit `null` values on non-nullable fields during `PATCH` via `model_fields_set`.
  - **Anonymity enforcement:** `PostSummary._mask_anonymous_author` runs on serialization for both `PostSummary` and `PostDetail`. When `is_anonymous=True`, it forces `author_name = "Anonymous Student"` and removes `author_id` from the JSON payload for **all** callers (guests, students, and officials), while `is_owner` still lets the author see Edit/Delete controls.
  - **Builder functions:** `build_post_summary`, `build_post_detail`, `build_comment_out`, and `build_attachment_meta` map ORM rows into clean response schemas.

### C. Auth & Role Guards

- **[`app/auth.py`](../app/auth.py)** — Stateless authentication with zero server-side session storage:
  - `hash_password` / `verify_password` (`bcrypt`), `create_access_token` / `decode_access_token` (HS256 JWT).
  - `verify_bearer_token_stateless`: checks JWT signature/expiry without hitting PostgreSQL (used before parsing multipart uploads so unauthenticated requests get `401` immediately).
  - Three `Depends(...)` guards:
    - `get_current_user` — requires valid JWT and existing user (`401` otherwise).
    - `get_optional_user` — returns `User` or `None` for public routes that personalize `has_voted` / `is_owner`.
    - `require_official` — enforces `user.role == 'official'` (`403` for students).

### D. Routes / Controllers (`app/routes/`)

- **[`app/routes/auth_routes.py`](../app/routes/auth_routes.py)** (`/api/auth`)
  - `POST /register`: checks duplicate email (`409`), hashes password, **hardcodes `role=student`** to prevent privilege escalation, returns `201` with JWT + user profile.
  - `POST /login`: verifies bcrypt hash (`401` on mismatch), returns JWT + user profile.
  - `GET /me`: returns the authenticated user's profile.
- **[`app/routes/post_routes.py`](../app/routes/post_routes.py)** (`/api/posts`)
  - `GET /`: paginated feed with PostgreSQL `TSVECTOR` full-text search (`q`), facet filters (`category`, repeatable multi-value `status`, `priority`, `department`), sorting (`top`, `newest`, `discussed`), archived filtering (`include_archived` honored only for officials), and batch `has_voted` lookup.
  - `POST /`: accepts **both** `application/json` and `multipart/form-data` (with optional `photo`), runs image processing in memory, and commits `Post` + `Attachment` atomically.
  - `GET /{post_id}`: full post detail with attachment metadata, non-archived duplicate parent summary, and chronological comments.
  - `PATCH /{post_id}` & `DELETE /{post_id}`: allows authors only while `status == 'open'` (`409` once triaged, `403` for other students), allows officials at any status, and blocks non-owners from unmasking anonymous posts (`403`). `DELETE` hard-deletes and cascades in PostgreSQL.
  - `POST /{post_id}/vote`: race-safe atomic vote toggle (`DELETE ... RETURNING` or `INSERT ... ON CONFLICT DO NOTHING RETURNING` + atomic SQL `vote_count = vote_count ± 1`).
  - `POST /{post_id}/comments`: inserts a comment and atomically increments `posts.comment_count`.
- **[`app/routes/attachment_routes.py`](../app/routes/attachment_routes.py)** (`/api/attachments`)
  - `GET /{attachment_id}`: streams compressed image bytes from `attachments.data` (`BYTEA`) with `ETag` + `If-None-Match` (`304 Not Modified`) and `?nocache=1` (`Cache-Control: no-store`) for fair bandwidth benchmarking.
- **[`app/routes/official_routes.py`](../app/routes/official_routes.py)** (`/api/official`)
  - Protected router-wide with `dependencies=[Depends(require_official)]` (`401` for guests, `403` for students).
  - `PATCH /posts/{post_id}/triage`: partial updates to `status`, `priority`, `assigned_department`, `duplicate_of_id`, `official_note`, and `is_archived`. When linking a duplicate, acquires `pg_advisory_xact_lock(322002)`, rejects self-links / missing / archived targets / transitive cycles (`A → B → A`), and auto-sets `status = 'closed'` unless an explicit `status` is also provided.
  - `GET /summary`: live SQL KPI dashboard payload.
  - `GET /export.csv`: uncapped streaming CSV download respecting active filters.
  - `GET /export.pdf`: styled in-memory PDF status report respecting active filters (`limit` `1..500`, default `100`).
- **Private route helpers** (prefixed with `_` — internal modules, not routers):
  - **[`app/routes/_post_helpers.py`](../app/routes/_post_helpers.py)**: `get_post_filter_params` (shared query-param parser for feed, CSV, and PDF, accepting repeatable `list[PostStatus]` for `status`) and `load_post_for_detail` (uses `.load_only(...)` on `Attachment` so post detail queries never fetch raw `BYTEA` image bytes).
  - **[`app/routes/_multipart.py`](../app/routes/_multipart.py)**: pure-RAM streaming `multipart/form-data` parser replacing Starlette's default `UploadFile` (which spools files >1 MB to temporary disk files). Enforces `MAX_UPLOAD_MB` mid-stream (`413`) with zero disk writes.

### E. Services (`app/services/`)

- **[`app/services/image_service.py`](../app/services/image_service.py)** — Pure in-memory `Pillow` pipeline (`process_image_bytes`): checks size (`413`), decodes & validates format (JPEG/PNG/WebP), applies `exif_transpose()`, converts RGBA/palette images to white-backed RGB, strips all EXIF metadata by re-encoding, resizes longest edge to `<= 1200px` (Lanczos), outputs WebP (or JPEG fallback), and assigns a non-identifying UUID filename (`issue-<16-hex>.webp`/`.jpg`) so original client filenames are never exposed.
- **[`app/services/report_service.py`](../app/services/report_service.py)** — Shared reporting & query engine:
  - `PostFilters`: single `WHERE`-clause builder (supporting single or multi-status `IN (...)` filtering) shared by `GET /api/posts`, `export.csv`, and `export.pdf` so exported data always matches the UI filters.
  - `get_official_summary`: live SQL `GROUP BY` aggregations (`by_status`, `by_category`, `by_department`, `by_priority`, `fixed_this_week`, `urgent_unassigned`), top 10 unresolved issues, and a zero-filled 7-day creation trend.
  - `stream_posts_csv`: lazy generator reading via a PostgreSQL server-side cursor (`yield_per=250`), flushing every 50 rows while masking anonymous authors.
  - `build_status_report_pdf`: pure in-memory `ReportLab` landscape Letter PDF containing 100%-scope KPI summary tables plus a capped top-issues table (`repeatRows=1`) with HTML/XML escaping and anonymity masking.

### F. Frontend / View Layer (`static/`)

Plain HTML5 + Tailwind CDN + Vanilla ES Modules (zero Node/Vite build step):

- **[`static/js/api.js`](../static/js/api.js)** — Central HTTP & session helper: attaches `Authorization: Bearer <token>` from `localStorage`, captures `X-Served-By` from every response to update `#served-by-host`, clears stale tokens on `401`, formats FastAPI `{ detail }` errors, downloads authenticated CSV/PDF blobs, builds repeatable query params (`buildPostQueryParams`), drives the shared status checkbox dropdown (`initStatusMultiSelect`), and exports `escapeHtml()` to prevent XSS.
- **[`static/index.html`](../static/index.html)** + **[`static/js/feed.js`](../static/js/feed.js)** — Centered student social feed (20 posts/page via `IntersectionObserver` + "Load More"), shared multi-status checkbox & category filters, official-note badge indicators (`✓ Resolution Note` / `Official Note`) on feed cards, uncropped photo previews, Submit/Edit issue modal with client-side image preview, and Post Detail view (`/posts/{id}` via `history.pushState`).
- **[`static/official.html`](../static/official.html)** + **[`static/js/official.js`](../static/js/official.js)** — Role-guarded Official Triage Dashboard: KPI cards, category/department progress bars, multi-facet filters (including the shared multi-status checkbox dropdown), 25-row inline triage table, and filtered CSV/PDF export triggers.
- **[`static/auth.html`](../static/auth.html)** — Unified **Sign In** tab (handling both students and officials with role-based redirects to `/` or `/official`) and **Student Register** tab, plus the demo-credentials helper card toggled by `GET /api/config`.
- **[`static/fallback.css`](../static/fallback.css)** — Self-contained local stylesheet so all pages remain clean and usable if Tailwind CDN is unavailable.

### G. Automated Tests (`tests/`)

- **[`tests/conftest.py`](../tests/conftest.py)** — Safety-checks that `TEST_DATABASE_URL` points exclusively to `flagged_test`, runs `init_db` once per session, truncates all 5 tables (`RESTART IDENTITY CASCADE`) before every test, and provides `db_session`, `app`, `client` (FastAPI `TestClient`), and factory helpers (`create_test_user`, `create_test_post`, `create_test_attachment`).
- `test_phase1_foundation.py` → `test_phase5_seeder.py` — Integration suites covering DB constraints, concurrent advisory-locked boots, auth/RBAC, full-text search, anonymity, EXIF stripping, zero-disk uploads, multi-threaded vote/comment/duplicate-link races, KPI accuracy, CSV streaming, PDF text verification, UI routes, and deterministic seeding invariants.

---

## 5. End-to-End Request Flow (`POST /api/posts` with Photo)

```mermaid
flowchart LR
    A["Browser (feed.js + api.js)"] -->|"FormData + Bearer JWT"| B["main.py (ServedByHeaderMiddleware)"]
    B --> C["post_routes.py (create_post)"]
    C -->|"Depends: _parse_create_post_payload"| D["auth.py + _multipart.py + schemas.py"]
    C -->|"Depends: get_db + get_current_user"| E["database.py + auth.py"]
    C -->|"process_image_bytes()"| F["image_service.py (Pillow in RAM)"]
    C -->|"ORM Transaction"| G["models.py -> PostgreSQL 16"]
    G -->|"build_post_detail()"| H["schemas.py (Anonymity Masking)"]
    H -->|"JSON + X-Served-By"| A
```

Step-by-step:

1. **Client:** [`feed.js`](../static/js/feed.js) submits a `FormData` payload through [`api.js`](../static/js/api.js) with `Authorization: Bearer <jwt>`.
2. **Middleware & Routing:** [`app/main.py`](../app/main.py) wraps the request in `ServedByHeaderMiddleware` and dispatches to `create_post` in [`app/routes/post_routes.py`](../app/routes/post_routes.py).
3. **Dependencies (`Depends`) run before the handler:**
   - `_parse_create_post_payload` verifies the JWT statelessly ([`app/auth.py`](../app/auth.py)), streams the multipart payload strictly in memory ([`app/routes/_multipart.py`](../app/routes/_multipart.py)), and validates text fields against `PostCreate` ([`app/schemas.py`](../app/schemas.py)).
   - `get_db` opens a pooled session ([`app/database.py`](../app/database.py)); `get_current_user` fetches the `User` row.
4. **Service:** `create_post` passes raw photo bytes to `process_image_bytes` ([`app/services/image_service.py`](../app/services/image_service.py)) for validation, EXIF stripping, resizing (`<= 1200px`), and WebP/JPEG encoding in RAM.
5. **Persistence:** `Post` and `Attachment` ORM objects ([`app/models.py`](../app/models.py)) are committed to PostgreSQL in a single transaction (PostgreSQL automatically populates `posts.search_tsv`).
6. **Serialization & Cleanup:** `build_post_detail` ([`app/schemas.py`](../app/schemas.py)) masks `author_name` and omits `author_id` if `is_anonymous=True`, `ServedByHeaderMiddleware` stamps `X-Served-By`, and `get_db` closes the session.

---

## 6. Key Design Invariants to Keep in Mind

- **100% Stateless App Tier:** No files written to local disk at runtime (uploads, CSV streams, and PDFs stay in RAM; photos live in PostgreSQL `BYTEA`). Any replica/Pod can be killed without losing data.
- **Multi-Replica Concurrency Safety:**
  - Schema boot serialized via `pg_advisory_xact_lock(322001)`.
  - Duplicate-link cycle checks serialized via `pg_advisory_xact_lock(322002)`.
  - Upvote uniqueness enforced by PostgreSQL `UNIQUE(post_id, user_id)` + atomic SQL counter updates.
- **Strict Anonymity:** `posts.author_id` is stored internally for ownership checks, but API responses, CSV exports, and PDF reports never expose it when `is_anonymous=True`.
