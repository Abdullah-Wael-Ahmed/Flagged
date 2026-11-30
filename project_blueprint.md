# Flagged — University Feedback & Issue Board (Engineering & Performance Testing Blueprint)

> **Course Project:** CET 322 — *One Service, Four Ways* (`1. CET322_Course_Project.pdf`)
> **Track:** **Track B — Education** *(Official track: "Services that a class or campus could use")*
> **Document Scope:** Complete application specification, tech stack, database schema, REST API, UI/UX layout, synthetic data seeder, and **Locust + k6** stress-testing & load-report playbook. *(Intentionally omits manual VM/Docker/Kubernetes/Hybrid deployment instructions so your team executes Stages 1–4 directly; includes only minimal app-level readiness hooks.)*

---

## 1. Executive Summary & Architectural Principles

### What the App Does
**Flagged** is a campus-wide web application where **university students** report problems or share feedback (broken lab PCs, Wi-Fi dead zones, lecture hall maintenance, schedule/service issues) with optional **photo evidence** and **anonymous posting**, while fellow students browse a **social-media-style feed** to upvote and comment on issues affecting them. **University officials** (IT, Facilities, Student Affairs, Academic Affairs, Campus Services) use a dedicated triage view to filter reports, assign departments, set priority, link duplicate issues, update resolution statuses (`Open → Under Review → In Progress → Fixed / Closed`), view live KPI summaries, and export **CSV & styled PDF reports**.

### Strictly 2 Components (Zero Extra Infrastructure)
| Component | Technology | Role |
| :--- | :--- | :--- |
| **1. Stateless Web Application** | Python 3.12 + **FastAPI** + Uvicorn *(serves REST API + Static HTML/JS/Tailwind UI)* | Handles UI delivery, JWT auth (`bcrypt`), issue feed/triage API, `Pillow` image resizing, and `ReportLab` PDF / CSV generation. Holds **zero** permanent state on local disk. |
| **2. Data Store** | **PostgreSQL 16** | Single source of truth for synthetic users, campus issues, upvotes, comments, and compressed photo bytes (`BYTEA`). |

### Why Every Design Choice Protects Your Deployment & Benchmarks
- **Stateless JWT Auth (`bcrypt`):** Any server replica validates any user's token without sticky sessions or Redis — AND `bcrypt` provides a genuine CPU-bound workload for login-spike tests.
- **Photos Stored in PostgreSQL (`BYTEA`):** Saving uploads to local container disk breaks multi-replica Pods (404s on other Pods) and loses images whenever a Pod is deleted. Resizing uploads in memory with `Pillow` (≤1200px WebP/JPEG) and storing them in PostgreSQL keeps every Pod 100% disposable, adds a real CPU resize workload, and enables network-bandwidth testing across deployments.
- **Feed + Paginated API:** Students get a modern **social-media-style feed** (20 posts per batch via infinite scroll / "Load More"), while officials get a **compact paginated triage table** — both powered by the exact same paginated `GET /api/posts` endpoint.
- **Section 9 Academic Integrity Built-In:** 100% synthetic student/official accounts and auto-generated sample photos; zero real student records; all secrets (`DATABASE_URL`, `JWT_SECRET`) read strictly from environment variables.
- **TA Checkpoint Answer ("Smallest Working Version"):** A student registers/logs in with a synthetic account, posts a campus issue to PostgreSQL, another student views the feed and upvotes it, and an official marks the issue `Fixed`.

---

## 2. Tech Stack & Exact Dependencies

### Backend (`requirements.txt`)
| Package | Purpose | Why Chosen |
| :--- | :--- | :--- |
| `fastapi` | Web & REST API framework | Auto-generates `/docs` Swagger UI for fast verification before load testing; super readable for TA Q&A. |
| `uvicorn[standard]` | ASGI server | Clean single-worker (`--workers 1`) predictability per container/Pod when comparing 1 VM vs. 2 vs. 4 replicas. |
| `sqlalchemy>=2.0` | ORM & connection pooling | Sync SQLAlchemy 2.0 + FastAPI standard `def` routes avoids async-ORM pitfalls while keeping connection pool sizes tunable for stress tests. |
| `psycopg[binary]` | PostgreSQL 16 driver | Fast, modern C-backed driver with clean connection pooling. |
| `bcrypt` | Password hashing | Real, standards-compliant CPU cost for synthetic login endpoints. |
| `PyJWT` | Stateless JWT auth | Zero session table overhead; works seamlessly behind any load balancer. |
| `pydantic[email]` | Request/response validation | Strict input validation and clean `422` errors. |
| `python-multipart` | Multipart photo upload parsing | Required by FastAPI for `UploadFile` photo forms. |
| `Pillow` | In-memory photo resizing & compression | Resizes uploaded photos (≤1200px, WebP/JPEG) AND generates synthetic campus test photos inside `seed.py`. |
| `reportlab` | On-demand PDF report generation | Pure-Python PDF generation (no headless browser or heavy OS libraries needed); ideal genuine CPU-bound scaling workload. |
| `python-dotenv` | Local `.env` loading | Keeps real credentials out of Git. |

### Frontend (Served Directly by FastAPI Static Mount)
- **HTML5 + Vanilla JavaScript (ES Modules) + Tailwind CSS (CDN)** — zero Node/Vite build step, tiny Docker image, instant edits.
- **Offline Safety Net:** Include a tiny local `/static/fallback.css` (basic layout, cards, badges, buttons) so the UI still renders cleanly if a university demo room loses internet access.

### Data Store & Load-Testing Tooling
- **Database:** PostgreSQL 16 (uses native `tsvector` + `GIN` index for fast full-text search across 10,000+ posts).
- **Load Testing:**
  - **Locust** (`pip install locust`) — Python-based fake user simulation, live web dashboard (RPS, p95/p99 latency spikes), and 1-click downloadable **HTML & CSV load reports**.
  - **k6** (free single binary) — Fast CLI spike/stress scripts with automated threshold checks and JSON/CSV summaries.

---

## 3. Roles, Permissions & Full Workflow Specification

### User Roles
1. **Guest (Unauthenticated):** Can browse/search the public student feed, view post details, photos, and comments. Cannot post, upvote, or comment.
2. **Student (`role = 'student'`):** Created via public `POST /api/auth/register` (cannot self-assign `official`).
3. **University Official (`role = 'official'`):** Pre-seeded synthetic staff accounts (e.g., IT, Facilities, Student Affairs, Academic Affairs, Admin) created by `seed.py`.

### Permissions Matrix
| Action | Guest | Student | University Official |
| :--- | :---: | :---: | :---: |
| Browse/search/filter public feed & view photos | Yes | Yes | Yes |
| Register synthetic student account & log in | Yes | Yes | Yes |
| Submit campus issue/feedback + optional photo | No | Yes | Yes |
| Toggle **"Post Anonymously"** (hides author name publicly; keeps `author_id` internally for ownership/moderation) | No | Yes | Yes |
| Edit or delete own post *(only while status is `open`)* | No | Yes | Yes |
| Upvote / remove upvote (strictly 1 per user per post) | No | Yes | Yes |
| Post comments (officials get an `"Official"` badge on comments) | No | Yes | Yes |
| Access Official Triage Dashboard (`/official`) | No | No (`403`) | Yes |
| Update post **status** (`open`, `under_review`, `in_progress`, `fixed`, `closed`) | No | No (`403`) | Yes |
| Set **priority** (`low`, `medium`, `high`, `urgent`) | No | No (`403`) | Yes |
| Assign **department** (`IT`, `Facilities`, `Student Affairs`, `Academic Affairs`, `Campus Services`) | No | No (`403`) | Yes |
| Mark post as **duplicate** linked to a primary issue (`duplicate_of_id`) | No | No (`403`) | Yes |
| Add/edit official resolution note | No | No (`403`) | Yes |
| Archive/delete spam or invalid posts (`is_archived = true` or hard delete) | No | No (`403`) | Yes |
| View Official KPI Summary & Export **CSV / PDF** reports | No | No (`403`) | Yes |

### Allowed Enum Values
- **Categories (`category`):** `labs`, `wifi_it`, `facilities`, `academics`, `campus_services`
- **Statuses (`status`):** `open`, `under_review`, `in_progress`, `fixed`, `closed`
- **Priorities (`priority`):** `low`, `medium`, `high`, `urgent`
- **Departments (`assigned_department`):** `IT`, `Facilities`, `Student Affairs`, `Academic Affairs`, `Campus Services`

---

## 4. UI Pages & User Experience Design

### Why Hybrid UX (Feed for Students + Table for Officials)
- **Student Board (`/`) = Social-Media-Style Feed:** Modern, familiar, and visually showcases photo attachments, status badges (`In Progress`, `Fixed`), location tags, upvote counters, and comment counts. Loads **20 posts per batch** via smooth infinite scroll with a fallback **"Load More"** button — keeps browser memory light even with 10,000 seeded rows.
- **Official Triage Dashboard (`/official`) = Compact Paginated Table:** University staff triaging dozens of tickets need dense rows, fast multi-facet filters, and inline status/priority/department dropdowns.

### Page Map (5 Clean Views)
1. **Student Feed (`/`)**
   - Top bar: App title, **"+ Report Issue"** CTA, Official Dashboard link *(visible only to officials)*, Login/Logout & synthetic user pill.
   - Filter bar: Instant keyword search box, Category pills, Status filter, Sort selector (*Most Upvoted*, *Newest*, *Most Discussed*).
   - Feed stream (cards):
     - Header: Author name *(or `Anonymous Student`)*, timestamp, campus location tag (`Building B - Lab 3`), colored Status badge, Priority badge *(if set)*, and Duplicate banner *(if linked to a parent issue)*.
     - Body: Issue title, 2–3 line preview, optional crisp photo preview (`loading="lazy"` pointing to `/api/attachments/{id}`).
     - Footer: Interactive Upvote button with live count, Comment count link, and subtle `Edit / Delete` controls if owned by current student & still `open`.
   - Bottom: Infinite scroll trigger + **"Load More"** button + tiny observability footer pill (`Served by: <hostname>`).
2. **Post Detail & Discussion (`/posts/:id`)**
   - Full issue description, full-size photo viewer, assigned department badge, official resolution note callout box (highlighted in green when `Fixed`), duplicate link banner (clickable to parent issue), upvote toggle, and chronological comment thread distinguishing student comments from highlighted **University Official** replies.
3. **Report / Edit Issue (`/submit` or Modal)**
   - Title, Description, Category dropdown, Building/Room Location input (e.g., `Engineering Hall 204`), **"Post Anonymously"** checkbox, and **Photo Upload** dropzone (accepts JPG/PNG/WebP up to 5 MB with client-side preview).
4. **University Official Triage Dashboard (`/official`)**
   - Top KPI Cards: Total Open, In Progress, Fixed This Week, Urgent Unassigned, plus compact bar breakdown by Category/Department.
   - Action Bar: **"Export CSV"** and **"Generate PDF Report"** buttons (respecting active filters!).
   - Multi-Filter Bar: Search, Status, Category, Assigned Department, Priority, Sort by Upvotes/Newest.
   - Compact Paginated Table (25 rows/page): Inline controls to change Status, Priority, Assigned Department, link a Duplicate Issue ID, add/edit an Official Resolution Note, or archive spam.
5. **Auth Page (`/auth`)**
   - Clean tab toggle between **Student Login / Register** and **University Official Login** *(includes a small "Synthetic Demo Credentials" helper card during development/demoing)*.

---

## 5. PostgreSQL 16 Database Schema

All 5 tables fit cleanly inside one PostgreSQL database (`flagged`), designed for multi-replica correctness, full-text search performance, and stateless photo persistence:

```sql
-- 1. Synthetic users (students and university officials)
CREATE TABLE users (
    id             SERIAL PRIMARY KEY,
    full_name      VARCHAR(100) NOT NULL,
    email          VARCHAR(120) UNIQUE NOT NULL,
    password_hash  VARCHAR(255) NOT NULL,                  -- bcrypt hash
    role           VARCHAR(16) NOT NULL DEFAULT 'student'  -- 'student' | 'official'
                   CHECK (role IN ('student', 'official')),
    department     VARCHAR(50) NULL,                       -- populated for officials
    created_at     TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 2. Campus issues & feedback posts
CREATE TABLE posts (
    id                  SERIAL PRIMARY KEY,
    author_id           INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    is_anonymous        BOOLEAN NOT NULL DEFAULT FALSE,
    title               VARCHAR(160) NOT NULL,
    description         TEXT NOT NULL,
    category            VARCHAR(32) NOT NULL
                        CHECK (category IN ('labs','wifi_it','facilities','academics','campus_services')),
    location            VARCHAR(100) NOT NULL,             -- e.g., 'Building B - Lab 3'
    status              VARCHAR(24) NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open','under_review','in_progress','fixed','closed')),
    priority            VARCHAR(16) NOT NULL DEFAULT 'medium'
                        CHECK (priority IN ('low','medium','high','urgent')),
    assigned_department VARCHAR(50) NULL,                  -- 'IT' | 'Facilities' | 'Student Affairs' | ...
    duplicate_of_id     INT NULL REFERENCES posts(id) ON DELETE SET NULL,
    official_note       TEXT NULL,
    is_archived         BOOLEAN NOT NULL DEFAULT FALSE,
    vote_count          INT NOT NULL DEFAULT 0,            -- denormalized for fast feed sorting
    comment_count       INT NOT NULL DEFAULT 0,
    created_at          TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMP NOT NULL DEFAULT NOW(),
    -- Generated full-text search vector for realistic multi-keyword search benchmarks
    search_tsv          TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('english', coalesce(title, '') || ' ' || coalesce(description, '') || ' ' || coalesce(location, ''))
    ) STORED
);

-- 3. Compressed photo attachments stored in PostgreSQL (keeps all app Pods 100% stateless!)
CREATE TABLE attachments (
    id          SERIAL PRIMARY KEY,
    post_id     INT UNIQUE NOT NULL REFERENCES posts(id) ON DELETE CASCADE, -- 1 photo per post
    filename    VARCHAR(160) NOT NULL,
    mime_type   VARCHAR(50) NOT NULL,                      -- 'image/webp' or 'image/jpeg'
    size_bytes  INT NOT NULL,
    width       INT NOT NULL,
    height      INT NOT NULL,
    data        BYTEA NOT NULL,                            -- resized image binary
    created_at  TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 4. Atomic 1-upvote-per-student table
CREATE TABLE votes (
    id          BIGSERIAL PRIMARY KEY,
    post_id     INT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    user_id     INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TIMESTAMP NOT NULL DEFAULT NOW(),
    UNIQUE (post_id, user_id)                              -- enforces no duplicate votes across multiple Pods
);

-- 5. Comments from students and university officials
CREATE TABLE comments (
    id          SERIAL PRIMARY KEY,
    post_id     INT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    author_id   INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body        TEXT NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Key Indexes for Fast Feed, Filtering & Benchmarks
CREATE INDEX idx_posts_search_tsv     ON posts USING GIN (search_tsv);
CREATE INDEX idx_posts_feed_sort      ON posts (is_archived, status, category, vote_count DESC, created_at DESC);
CREATE INDEX idx_posts_department     ON posts (assigned_department, priority, status);
CREATE INDEX idx_posts_created_at     ON posts (created_at DESC);
CREATE INDEX idx_comments_post_id     ON comments (post_id, created_at ASC);
CREATE INDEX idx_votes_post_id        ON votes (post_id);
```

### Why Photo Storage Works Cleanly Under Scaling & Pod Failure
- On upload (`POST /api/posts`), FastAPI reads the uploaded image (max **5 MB** raw input), validates it is a real image via `Pillow`, strips EXIF metadata, resizes it proportionally to **max 1200px width/height**, encodes it as compressed **JPEG/WebP (~80–250 KB)**, and saves the bytes in `attachments.data`.
- `GET /api/attachments/{id}` streams those bytes back with `Content-Type` and `ETag` headers from whichever Pod receives the request.
- Deleting any application Pod never loses a single image because all data lives safely in PostgreSQL.

---

## 6. Complete REST API Specification

Every response includes header `X-Served-By: <os.hostname()>` so clients and load-test logs can verify multi-replica distribution.

### A. Authentication (`/api/auth`)
| Method & Path | Auth | Purpose | Workload Tag |
| :--- | :--- | :--- | :--- |
| `POST /api/auth/register` | Public | Create synthetic `student` account (`full_name`, `email`, `password`), hash with `bcrypt`, return JWT | **CPU-Bound** (`bcrypt`) + Write |
| `POST /api/auth/login` | Public | Verify credentials (`bcrypt.checkpw`), return `{ access_token, user }` JWT | **CPU-Bound** (`bcrypt`) + Read |
| `GET /api/auth/me` | Student / Official | Validate JWT and return current synthetic profile & role | Fast Auth Read |

### B. Feed & Issues (`/api/posts`)
| Method & Path | Auth | Purpose | Workload Tag |
| :--- | :--- | :--- | :--- |
| `GET /api/posts` | Public (opt. JWT for `has_voted`) | Paginated social feed & official search. Query params: `q`, `category`, `status`, `priority`, `department`, `sort` (`top` \| `newest` \| `discussed`), `limit` (default `20`, max `100`), `offset` (or `cursor`), `include_archived` (official only). Returns `{ items, total, next_offset, has_more }` — hides `author_name` as `"Anonymous Student"` when `is_anonymous=true`. | **Heavy Search / Filter Read** |
| `POST /api/posts` | Student / Official | `multipart/form-data` (or JSON): creates issue + optional photo upload (resized via `Pillow` into `attachments`). | **CPU-Bound** *(with photo)* + Write |
| `GET /api/posts/{id}` | Public (opt. JWT) | Full post details, attachment metadata (`attachment_url`), linked `duplicate_of` summary, and comments list. | Multi-Table Join Read |
| `PATCH /api/posts/{id}` | Author (while `open`) or Official | Edit title, description, category, location, or `is_anonymous`. | Light Write |
| `DELETE /api/posts/{id}` | Author (while `open`) or Official | Delete own `open` post (student) or archive/delete spam (official). | Light Write |

### C. Attachments (`/api/attachments`)
| Method & Path | Auth | Purpose | Workload Tag |
| :--- | :--- | :--- | :--- |
| `GET /api/attachments/{id}` | Public | Streams resized photo bytes from PostgreSQL `BYTEA` (`image/webp` or `image/jpeg`). Supports `?nocache=1` for fair benchmark testing. | **Large-Payload / Bandwidth Read** |

### D. Student Engagement (`/api/posts/{id}/vote` & `/comments`)
| Method & Path | Auth | Purpose | Workload Tag |
| :--- | :--- | :--- | :--- |
| `POST /api/posts/{id}/vote` | Student / Official | Atomic toggle inside DB transaction: inserts into `votes` (or deletes if already present) and updates `posts.vote_count` (`+1` or `-1`). Returns `{ voted: bool, vote_count: int }`. | **High-Concurrency Atomic Write** |
| `POST /api/posts/{id}/comments` | Student / Official | Adds a comment, increments `posts.comment_count`, returns comment with `author_role` (`student` vs. `official`). | Light Write |

### E. University Official Triage, KPIs & Exports (`/api/official`)
| Method & Path | Auth | Purpose | Workload Tag |
| :--- | :--- | :--- | :--- |
| `PATCH /api/official/posts/{id}/triage` | **Official Only** | Update any combination of `status`, `priority`, `assigned_department`, `duplicate_of_id`, `official_note`, `is_archived`. Prevents self-duplicate loops. | Transactional Write |
| `GET /api/official/summary` | **Official Only** | Live KPI aggregation: counts by `status`, `category`, `assigned_department`, `priority`, top 10 unresolved highest-voted issues, and 7-day trend. | **Heavy SQL Aggregation Read** |
| `GET /api/official/export.csv` | **Official Only** | Streams filtered campus issues as downloadable CSV (accepts same filter params as `/api/posts`). | DB Scan + Streaming |
| `GET /api/official/export.pdf` | **Official Only** | Renders a styled **Flagged — Campus Issue Status Report PDF** via `ReportLab` (KPI summary table + top filtered issues table + timestamp + serving host). | **Heavy CPU-Bound** |

### F. Observability & App Readiness
| Method & Path | Auth | Purpose | Workload Tag |
| :--- | :--- | :--- | :--- |
| `GET /health` | Public | Executes `SELECT 1` on PostgreSQL; returns `200 OK` `{ "status": "ok", "db": "connected", "host": "<hostname>" }` or `503 Service Unavailable`. | Health Check |

---

## 7. App-Level Deployment-Readiness Hooks (Deployment-Agnostic)

Because your team will deploy this exact codebase across 4 different environments manually, build these 5 small habits into the app from Day 1 so **zero code changes** are needed later:

1. **All Config via Environment Variables (`.env.example` committed, `.env` gitignored):**
   ```env
   DATABASE_URL=postgresql+psycopg://flagged_user:CHANGE_ME@127.0.0.1:5432/flagged
   JWT_SECRET=CHANGE_ME_TO_A_RANDOM_64_CHAR_HEX_STRING
   JWT_EXPIRE_MINUTES=120
   DB_POOL_SIZE=10
   DB_MAX_OVERFLOW=20
   BCRYPT_ROUNDS=10
   MAX_UPLOAD_MB=5
   APP_PORT=8000
   ```
2. **Automatic Schema Initialization on Boot (Optional Flag):** Provide a clean `scripts/init_db.py` (or idempotent `CREATE TABLE IF NOT EXISTS` startup hook) so spinning up a fresh database in any stage takes one command.
3. **Stateless Execution:** Never write uploaded files, CSVs, or PDFs to disk — generate CSV/PDF streams and `Pillow` resized images purely in memory (`io.BytesIO`).
4. **Hostname Observability:** Attach FastAPI middleware adding `X-Served-By: socket.gethostname()` to every HTTP response and render it subtly in the page footer.
5. **Tunable Pool & Worker Settings:** Keeping `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, and `BCRYPT_ROUNDS` configurable via env vars ensures consistent, fair measurements across all 4 deployment models.

---

## 8. Clean Project Folder Structure

```text
flagged/
├── .env.example                 # Template env vars (safe to commit; real .env is gitignored)
├── .gitignore
├── requirements.txt             # App dependencies (FastAPI, SQLAlchemy, Pillow, ReportLab, etc.)
├── app/
│   ├── main.py                  # FastAPI entrypoint, static mount, X-Served-By middleware, /health
│   ├── config.py                # Reads env vars (DATABASE_URL, JWT_SECRET, pool settings)
│   ├── database.py              # SQLAlchemy engine, pool config, get_db dependency
│   ├── models.py                # SQLAlchemy ORM models matching PostgreSQL schema
│   ├── schemas.py               # Pydantic request/response schemas
│   ├── auth.py                  # bcrypt helpers, JWT creation/decoding, get_current_user, require_official
│   ├── routes/
│   │   ├── auth_routes.py       # /api/auth/register, /login, /me
│   │   ├── post_routes.py       # /api/posts CRUD, feed search/filter, /vote, /comments
│   │   ├── attachment_routes.py # /api/attachments/{id} streaming + Pillow resize helper
│   │   └── official_routes.py   # /api/official triage, summary KPIs, CSV & PDF exports
│   └── services/
│       ├── image_service.py     # Pillow validation, EXIF strip, resize <=1200px, WebP/JPEG bytes
│       └── report_service.py    # ReportLab PDF builder & CSV streaming helper
├── static/
│   ├── index.html               # Student social-media feed + post detail + submit modal
│   ├── official.html            # University Official triage table + KPIs + export controls
│   ├── auth.html                # Login / Register screen
│   ├── fallback.css             # Minimal offline-safe styling backup
│   └── js/
│       ├── api.js               # Fetch wrapper (JWT token handling, X-Served-By capture)
│       ├── feed.js              # Infinite scroll / Load More feed, search, upvote, photo upload
│       └── official.js          # Paginated triage table, inline updates, KPI charts, exports
├── scripts/
│   ├── schema.sql               # Raw PostgreSQL 16 DDL + GIN & composite indexes
│   └── seed.py                  # Deterministic synthetic seeder (10k posts, 50k votes, synthetic photos)
└── load_tests/
    ├── requirements-test.txt    # locust
    ├── locustfile.py            # Fake Student + Official user personas & live Web UI scenarios
    ├── k6/
    │   ├── 01_baseline.js       # Baseline feed + search latency
    │   ├── 02_outage_spike.js   # Campus Wi-Fi outage spike (bcrypt logins + concurrent upvotes)
    │   ├── 03_cpu_scaling.js    # Heavy CPU test (PDF report exports + photo uploads)
    │   ├── 04_photo_feed.js     # Large-payload photo streaming test (highlights Hybrid DB network)
    │   └── 05_failover.js       # Steady traffic while killing app/container/Pod (measures 5xx & downtime)
    └── reports/                 # Output folder for exported Locust HTML/CSV & k6 JSON summaries
```

---

## 9. Synthetic Data Seeder (`scripts/seed.py`)

To make every benchmark scientifically fair across all 4 deployment stages, `seed.py` uses a **fixed random seed (`SEED = 322`)** so every deployment gets the **exact same dataset**:

| Entity | Default Count | Details |
| :--- | :---: | :--- |
| **Synthetic Students** | `200` | `student_001@campus.test` … `student_200@campus.test` (shared synthetic test password, e.g., `DemoStudent!2026`, pre-hashed with `bcrypt`) |
| **Synthetic Officials** | `5` | One per department (`official_it@campus.test`, `official_facilities@campus.test`, `official_affairs@campus.test`, `official_academics@campus.test`, `official_services@campus.test`) |
| **Campus Issue Posts** | `10,000` | Realistic synthetic combinations of categories (`labs`, `wifi_it`, `facilities`, `academics`, `campus_services`), buildings/rooms (`Building A–E`, `Labs 1–12`, `Halls 101–305`), statuses, priorities, ~15% anonymous, ~5% linked duplicates |
| **Synthetic Photo Attachments** | `1,000` | Generated programmatically with `Pillow` (1000×700 textured/labeled mock campus issue cards saved as ~100–180 KB JPEG/WebP) — zero real/copyrighted photos needed! |
| **Upvotes (`votes`)** | `50,000` | Distributed realistically (Zipf/hot-post distribution so top 50 issues have 150–200 votes each) |
| **Comments** | `20,000` | Mix of student confirmations and official progress updates |

### Helpful Seeder CLI Flags
- `python scripts/seed.py --reset` — Truncates tables and re-seeds cleanly.
- `python scripts/seed.py --small` — Fast 500-post seed for quick dev sanity checks.
- **Auto-exports `load_tests/test_manifest.json`** containing valid synthetic student/official credentials, top hot post IDs, and attachment IDs so both **Locust** and **k6** pick up valid IDs automatically with zero manual edits!

---

## 10. Performance Testing & Load Report Playbook (Locust + k6)

### A. Fake User Personas (for `locustfile.py`)
Locust simulates realistic mixed campus traffic by assigning weighted behaviors to virtual users:

1. **`StudentBrowserUser` (Weight: 5 — Read & Photo Heavy)**
   - Loads initial feed (`GET /api/posts?limit=20&offset=0`), scrolls to page 2 (`offset=20`), fetches 3 visible photo attachments (`GET /api/attachments/{id}`), runs a random keyword search (`GET /api/posts?q=wifi&category=wifi_it`), and opens 1 post detail page.
2. **`StudentEngagedUser` (Weight: 3 — Auth + Write + Photo Upload)**
   - Logs in once via `POST /api/auth/login` (`bcrypt`), toggles upvotes on 2 hot posts (`POST /api/posts/{id}/vote`), posts a comment, and occasionally submits a new issue with a synthetic 800 KB photo upload (`POST /api/posts` → triggers `Pillow` resize + `BYTEA` insert).
3. **`UniversityOfficialUser` (Weight: 1 — Triage + Heavy CPU Reporting)**
   - Logs in as an official, queries `/api/official/summary`, runs filtered triage searches, updates a post status/priority, and periodically triggers **`GET /api/official/export.pdf`** (`ReportLab` CPU workload) or `export.csv`.

### B. The 6 Targeted Benchmark Scenarios (k6 + Locust)

| # | Test Scenario | Target Endpoints | Load Profile | Primary Bottleneck Exposed | Expected 4-Stage Contrast |
| :---: | :--- | :--- | :--- | :--- | :--- |
| **1** | **Baseline Sanity** | Feed (`GET /api/posts`), Post Detail, `/health` | `5 VUs` for `30s` | Base network & app overhead | Exposes the clean +2–10ms cross-network DB hop in **Hybrid** vs. local VM/Docker. |
| **2** | **Search & Feed Stress** | `GET /api/posts?q=...&category=...&sort=top` | Ramp `10 → 200 VUs` over `60s` | DB full-text search + serialization | Single VM/Docker hits latency ceiling early; K8s 2→4 Pods lowers p95 & raises RPS. |
| **3** | **Campus Outage Spike** *(Latency Spike)* | `POST /api/auth/login` + `POST /api/posts/{hot_id}/vote` | `10 VUs (15s)` → **spike `250 VUs (25s)`** → `10 VUs (15s)` | `bcrypt` CPU spike + hot-row write contention | Massive **p95/p99 latency spike** on 1 VM/container vs. smooth recovery on 4 Pods; proves `UNIQUE` vote integrity across replicas. |
| **4** | **CPU Scaling Showdown** *(2 vs 4 Replicas)* | `GET /api/official/export.pdf` + `POST /api/posts` (with photo) | Constant **`40 VUs` for `60s`** | Pure CPU (`ReportLab` PDF + `Pillow` resize) | **Most dramatic chart in your report:** near-linear throughput jump & ~40–50% latency drop scaling **2 → 4 K8s replicas**. |
| **5** | **Photo Feed Bandwidth** *(Hybrid Showcase)* | `GET /api/posts?limit=20` + `GET /api/attachments/{id}?nocache=1` | `80 VUs` for `45s` | DB `BYTEA` read + network transfer | Directly contrasts in-cluster DB transfer (Stage 3) vs. VM-over-network transfer (Stage 4 Hybrid) + peak RAM. |
| **6** | **Mid-Traffic Failover** *(Self-Healing)* | Mixed feed + upvotes at steady **`20 req/s`** for `60s` | Stop app / container / delete Pod at `t = 25s` | Availability & recovery time | **Full outage** (100% 5xx until manual restart) on VM & Docker vs. **near-zero 5xx** and automatic Pod replacement in K8s & Hybrid with 0 lost posts/photos. |

### C. Generating Downloadable Load Reports (For Your Technical Report & Backup Video)

#### 1. Locust (Live Visual Charts + Standalone HTML & CSV Reports)
- **Interactive Web UI (great for screenshots & 3-min backup video):**
  ```bash
  locust -f load_tests/locustfile.py --host http://<TARGET_HOST>:<PORT>
  # Open http://localhost:8089 -> set Users & Spawn Rate -> download HTML Report when done
  ```
- **Headless Automated Report Export (per deployment stage):**
  ```bash
  locust -f load_tests/locustfile.py \
    --host http://<TARGET_HOST>:<PORT> \
    --headless -u 150 -r 15 -t 60s \
    --html load_tests/reports/stage3_k8s_4replicas.html \
    --csv load_tests/reports/stage3_k8s_4replicas
  ```
  *Produces:* Full standalone `.html` report (embedded RPS, response-time percentile, and failure charts) plus `_stats.csv` and `_stats_history.csv` for plotting side-by-side comparisons!

#### 2. k6 (Scripted Spike, CPU & Failover Runs + JSON Summary)
```bash
k6 run \
  -e BASE_URL=http://<TARGET_HOST>:<PORT> \
  --summary-export=load_tests/reports/k6_spike_stage4_hybrid.json \
  load_tests/k6/02_outage_spike.js
```

### D. Master Measurement Table (Course Table 7 + Extended Performance Metrics)
Collect every row below across all 4 stages so your **Section 7.2 Report** covers both the mandatory rubric and deep engineering evidence:

| Metric Category | Measure | Stage 1: VM | Stage 2: Docker | Stage 3: K8s (2→4 Pods) | Stage 4: Hybrid |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Mandatory (Table 7)** | Time to start the service (s) | | | | |
| **Mandatory (Table 7)** | Disk space used (MB / GB) | | | | |
| **Mandatory (Table 7)** | Memory used when idle (MB) | | | | |
| **Mandatory (Table 7)** | Behaviour when stopped / Pod deleted | | | | |
| **Mandatory (Table 7)** | Effort to run 4 copies | | | | |
| **Performance (Test 1)** | Baseline feed avg / p95 latency (ms) | | | | |
| **Performance (Test 3)** | Outage Spike peak p95 / p99 latency (ms) | | | | |
| **Performance (Test 4)** | CPU Scaling throughput — PDF/Photo (req/s) | | | *(record 2 vs 4)* | *(record 2 vs 4)* |
| **Performance (Test 5)** | Photo Feed p95 latency & throughput (MB/s) | | | | |
| **Performance (Test 6)** | Failover dropped requests (`HTTP 5xx`) & downtime (s) | | | | |
| **Resource Under Load** | Peak RAM (MB) & Peak CPU (%) during stress | | | | |
