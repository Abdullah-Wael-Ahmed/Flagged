-- Flagged PostgreSQL 16 Schema (Idempotent)

-- 1. Synthetic users (students and university officials)
CREATE TABLE IF NOT EXISTS users (
    id             SERIAL PRIMARY KEY,
    full_name      VARCHAR(100) NOT NULL,
    email          VARCHAR(120) UNIQUE NOT NULL,
    password_hash  VARCHAR(255) NOT NULL,
    role           VARCHAR(16) NOT NULL DEFAULT 'student'
                   CHECK (role IN ('student', 'official')),
    department     VARCHAR(50) NULL,
    created_at     TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 2. Compressed photo attachments stored in PostgreSQL (reusable across posts)
CREATE TABLE IF NOT EXISTS attachments (
    id          SERIAL PRIMARY KEY,
    filename    VARCHAR(160) NOT NULL,
    mime_type   VARCHAR(50) NOT NULL,
    size_bytes  INT NOT NULL,
    width       INT NOT NULL,
    height      INT NOT NULL,
    data        BYTEA NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT NOW()
);

-- 3. Campus issues & feedback posts
CREATE TABLE IF NOT EXISTS posts (
    id                  SERIAL PRIMARY KEY,
    author_id           INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    attachment_id       INT NULL REFERENCES attachments(id) ON DELETE SET NULL,
    is_anonymous        BOOLEAN NOT NULL DEFAULT FALSE,
    title               VARCHAR(160) NOT NULL,
    description         TEXT NOT NULL,
    category            VARCHAR(32) NOT NULL
                        CHECK (category IN ('labs','wifi_it','facilities','academics','campus_services')),
    location            VARCHAR(100) NOT NULL,
    status              VARCHAR(24) NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open','under_review','in_progress','fixed','closed')),
    priority            VARCHAR(16) NOT NULL DEFAULT 'medium'
                        CHECK (priority IN ('low','medium','high','urgent')),
    assigned_department VARCHAR(50) NULL,
    duplicate_of_id     INT NULL REFERENCES posts(id) ON DELETE SET NULL,
    official_note       TEXT NULL,
    is_archived         BOOLEAN NOT NULL DEFAULT FALSE,
    vote_count          INT NOT NULL DEFAULT 0,
    comment_count       INT NOT NULL DEFAULT 0,
    created_at          TIMESTAMP NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMP NOT NULL DEFAULT NOW(),
    search_tsv          TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('english', coalesce(title, '') || ' ' || coalesce(description, '') || ' ' || coalesce(location, ''))
    ) STORED
);

-- 4. Atomic 1-upvote-per-student table
CREATE TABLE IF NOT EXISTS votes (
    id          BIGSERIAL PRIMARY KEY,
    post_id     INT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    user_id     INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  TIMESTAMP NOT NULL DEFAULT NOW(),
    UNIQUE (post_id, user_id)
);

-- 5. Comments from students and university officials
CREATE TABLE IF NOT EXISTS comments (
    id          SERIAL PRIMARY KEY,
    post_id     INT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    author_id   INT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body        TEXT NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Key Indexes for Fast Feed, Filtering & Benchmarks
CREATE INDEX IF NOT EXISTS idx_posts_search_tsv     ON posts USING GIN (search_tsv);
CREATE INDEX IF NOT EXISTS idx_posts_feed_sort      ON posts (is_archived, status, category, vote_count DESC, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_posts_department     ON posts (assigned_department, priority, status);
CREATE INDEX IF NOT EXISTS idx_posts_created_at     ON posts (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_comments_post_id     ON comments (post_id, created_at ASC);
CREATE INDEX IF NOT EXISTS idx_votes_post_id        ON votes (post_id);
