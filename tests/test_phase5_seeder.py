"""Phase 5 tests: deterministic synthetic seeder (SEED = 322), invariants, and manifest API."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.schemas import ANONYMOUS_AUTHOR_NAME
from scripts.seed import OFFICIAL_PASSWORD, SEED, STUDENT_PASSWORD, seed_database
from tests.conftest import get_test_database_url

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SEED_SCRIPT = PROJECT_ROOT / "scripts" / "seed.py"


def _run_seed_cli(
    *extra_args: str,
    manifest_path: Path,
) -> subprocess.CompletedProcess[str]:
    """Execute scripts/seed.py via subprocess strictly against flagged_test."""
    env = os.environ.copy()
    env["DATABASE_URL"] = get_test_database_url()
    env["BCRYPT_ROUNDS"] = "4"
    return subprocess.run(
        [
            sys.executable,
            str(SEED_SCRIPT),
            *extra_args,
            "--manifest-path",
            str(manifest_path),
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _fetch_table_counts(executable: Engine | Session) -> dict[str, int]:
    stmt = text(
        """
        SELECT 'users', COUNT(*) FROM users
        UNION ALL SELECT 'posts', COUNT(*) FROM posts
        UNION ALL SELECT 'attachments', COUNT(*) FROM attachments
        UNION ALL SELECT 'votes', COUNT(*) FROM votes
        UNION ALL SELECT 'comments', COUNT(*) FROM comments
        """
    )
    if isinstance(executable, Engine):
        with executable.connect() as conn:
            rows = conn.execute(stmt).all()
    else:
        rows = executable.execute(stmt).all()
    return {str(name): int(count) for name, count in rows}


def test_small_seed_exact_counts(db_session: Session, tmp_path: Path) -> None:
    """Running seed.py --small --reset against flagged_test populates exact counts."""
    manifest_path = tmp_path / "test_manifest.json"
    result = _run_seed_cli("--small", "--reset", manifest_path=manifest_path)
    assert result.returncode == 0, f"stderr={result.stderr}\nstdout={result.stdout}"

    assert _fetch_table_counts(db_session) == {
        "users": 55,
        "posts": 500,
        "attachments": 50,
        "votes": 2500,
        "comments": 1000,
    }
    assert manifest_path.exists()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["seed"] == SEED
    assert manifest["mode"] == "small"
    assert len(manifest["student_emails"]) == 50
    assert len(manifest["official_emails"]) == 5
    assert len(manifest["hot_post_ids"]) == 50
    assert len(manifest["post_ids"]) == 200
    assert len(manifest["attachment_ids"]) == 50


def test_seed_without_reset_refuses_populated_db(
    test_engine: Engine,
    tmp_path: Path,
) -> None:
    """Running seed without --reset fails cleanly when tables already contain rows."""
    manifest_path = tmp_path / "manifest.json"
    seed_database(
        test_engine,
        reset=True,
        small=True,
        manifest_path=manifest_path,
        bcrypt_rounds=4,
    )

    result = _run_seed_cli("--small", manifest_path=manifest_path)
    assert result.returncode != 0
    assert "--reset" in result.stderr

    with pytest.raises(RuntimeError, match="--reset"):
        seed_database(
            test_engine,
            reset=False,
            small=True,
            manifest_path=manifest_path,
            bcrypt_rounds=4,
        )


def _snapshot_determinism_metrics(test_engine: Engine) -> tuple[dict[str, int], list[Any], list[Any]]:
    """Read DB snapshot in a short-lived connection so zero locks remain held across CLI runs."""
    counts = _fetch_table_counts(test_engine)
    with test_engine.connect() as conn:
        first_last = [
            tuple(row)
            for row in conn.execute(
                text(
                    "(SELECT id, title FROM posts ORDER BY id ASC LIMIT 1) "
                    "UNION ALL "
                    "(SELECT id, title FROM posts ORDER BY id DESC LIMIT 1)"
                )
            ).all()
        ]
        top_10 = [
            tuple(row)
            for row in conn.execute(
                text(
                    "SELECT id, vote_count FROM posts "
                    "WHERE is_archived = FALSE "
                    "ORDER BY vote_count DESC, created_at DESC, id DESC LIMIT 10"
                )
            ).all()
        ]
    return counts, first_last, top_10


def test_small_seed_determinism(test_engine: Engine, tmp_path: Path) -> None:
    """Two --small --reset runs produce identical data and byte-identical manifests."""
    manifest_1 = tmp_path / "manifest_1.json"
    manifest_2 = tmp_path / "manifest_2.json"

    res_1 = _run_seed_cli("--small", "--reset", manifest_path=manifest_1)
    assert res_1.returncode == 0, res_1.stderr

    counts_1, first_last_1, top_10_1 = _snapshot_determinism_metrics(test_engine)
    bytes_1 = manifest_1.read_bytes()

    res_2 = _run_seed_cli("--small", "--reset", manifest_path=manifest_2)
    assert res_2.returncode == 0, res_2.stderr

    counts_2, first_last_2, top_10_2 = _snapshot_determinism_metrics(test_engine)
    bytes_2 = manifest_2.read_bytes()

    assert counts_1 == counts_2
    assert first_last_1 == first_last_2
    assert top_10_1 == top_10_2
    assert bytes_1 == bytes_2


def test_counter_and_duplicate_invariants(
    test_engine: Engine,
    db_session: Session,
    tmp_path: Path,
) -> None:
    """SQL audit confirms exact counters, anonymity ratio, search_tsv, and acyclic duplicates."""
    manifest_path = tmp_path / "manifest.json"
    manifest = seed_database(
        test_engine,
        reset=True,
        small=True,
        manifest_path=manifest_path,
        bcrypt_rounds=4,
    )

    bad_vote_counts = db_session.execute(
        text(
            """
            SELECT COUNT(*) FROM posts p
            WHERE p.vote_count != (SELECT COUNT(*) FROM votes v WHERE v.post_id = p.id)
            """
        )
    ).scalar_one()
    bad_comment_counts = db_session.execute(
        text(
            """
            SELECT COUNT(*) FROM posts p
            WHERE p.comment_count != (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id)
            """
        )
    ).scalar_one()
    assert bad_vote_counts == 0
    assert bad_comment_counts == 0

    null_search_tsv = db_session.execute(
        text("SELECT COUNT(*) FROM posts WHERE search_tsv IS NULL")
    ).scalar_one()
    assert null_search_tsv == 0

    anon_count = db_session.execute(
        text("SELECT COUNT(*) FROM posts WHERE is_anonymous = TRUE")
    ).scalar_one()
    assert 65 <= anon_count <= 85  # ~15% of 500

    dup_rows = db_session.execute(
        text("SELECT id, duplicate_of_id FROM posts WHERE duplicate_of_id IS NOT NULL")
    ).all()
    assert 20 <= len(dup_rows) <= 30  # ~5% of 500

    self_links = sum(1 for post_id, parent_id in dup_rows if post_id == parent_id)
    assert self_links == 0

    parent_map = dict(
        db_session.execute(text("SELECT id, duplicate_of_id FROM posts")).all()
    )
    archived_ids = {
        int(row[0])
        for row in db_session.execute(
            text("SELECT id FROM posts WHERE is_archived = TRUE")
        ).all()
    }
    assert len(archived_ids) > 0

    for child_id, parent_id in dup_rows:
        assert parent_id not in archived_ids
        visited = {child_id}
        cursor = parent_id
        while cursor is not None:
            assert cursor not in visited, f"Cycle detected at post {cursor}"
            visited.add(cursor)
            cursor = parent_map[cursor]

    # Manifest IDs must exclude archived posts so load tests never hit unexpected 404s.
    assert set(manifest["hot_post_ids"]).isdisjoint(archived_ids)
    assert set(manifest["post_ids"]).isdisjoint(archived_ids)
    archived_att_count = db_session.execute(
        text(
            """
            SELECT COUNT(*) FROM attachments a
            JOIN posts p ON p.id = a.post_id
            WHERE a.id = ANY(:att_ids) AND p.is_archived = TRUE
            """
        ),
        {"att_ids": manifest["attachment_ids"]},
    ).scalar_one()
    assert archived_att_count == 0


def test_seeded_attachments_valid_images(
    test_engine: Engine,
    db_session: Session,
    tmp_path: Path,
) -> None:
    """All seeded attachment BYTEA payloads decode with Pillow and match stored metadata."""
    seed_database(
        test_engine,
        reset=True,
        small=True,
        manifest_path=tmp_path / "manifest.json",
        bcrypt_rounds=4,
    )

    rows = db_session.execute(
        text("SELECT id, mime_type, size_bytes, width, height, data FROM attachments ORDER BY id")
    ).all()
    assert len(rows) == 50

    for att_id, mime_type, size_bytes, width, height, data in rows:
        raw = bytes(data)
        assert mime_type == "image/jpeg"
        assert width == 1000
        assert height == 700
        assert len(raw) == size_bytes
        assert 50_000 <= size_bytes <= 250_000, f"Unexpected size for attachment {att_id}: {size_bytes}"

        with Image.open(io.BytesIO(raw)) as verifier:
            verifier.verify()
        with Image.open(io.BytesIO(raw)) as img:
            assert img.format == "JPEG"
            assert img.size == (width, height)


def test_manifest_credentials_and_ids_work_against_api(
    test_engine: Engine,
    db_session: Session,
    client: TestClient,
    tmp_path: Path,
) -> None:
    """Credentials, hot posts, attachments, search, and official KPIs from manifest work end-to-end."""
    manifest_path = tmp_path / "test_manifest.json"
    manifest = seed_database(
        test_engine,
        reset=True,
        small=True,
        manifest_path=manifest_path,
        bcrypt_rounds=4,
    )
    assert manifest["student_password"] == STUDENT_PASSWORD
    assert manifest["official_password"] == OFFICIAL_PASSWORD

    # Login with sample student credentials from manifest.
    student_login = client.post(
        "/api/auth/login",
        json={
            "email": manifest["student_emails"][0],
            "password": manifest["student_password"],
        },
    )
    assert student_login.status_code == 200
    student_payload = student_login.json()
    assert student_payload["user"]["role"] == "student"
    student_headers = {"Authorization": f"Bearer {student_payload['access_token']}"}

    # Login with every department official credential from manifest.
    official_token = ""
    for official_email in manifest["official_emails"]:
        off_login = client.post(
            "/api/auth/login",
            json={
                "email": official_email,
                "password": manifest["official_password"],
            },
        )
        assert off_login.status_code == 200
        off_payload = off_login.json()
        assert off_payload["user"]["role"] == "official"
        if not official_token:
            official_token = off_payload["access_token"]
    official_headers = {"Authorization": f"Bearer {official_token}"}

    # Manifest hot_post_ids and sample post_ids resolve cleanly.
    for post_id in manifest["hot_post_ids"][:5] + manifest["post_ids"][:5]:
        post_resp = client.get(f"/api/posts/{post_id}", headers=student_headers)
        assert post_resp.status_code == 200

    # Seeded anonymous post preserves strict anonymity even for officials.
    anon_post_id = db_session.execute(
        text("SELECT id FROM posts WHERE is_anonymous = TRUE AND is_archived = FALSE LIMIT 1")
    ).scalar_one()
    anon_resp = client.get(f"/api/posts/{anon_post_id}", headers=official_headers)
    assert anon_resp.status_code == 200
    anon_data = anon_resp.json()
    assert anon_data["author_name"] == ANONYMOUS_AUTHOR_NAME
    assert "author_id" not in anon_data

    # Manifest attachment_ids stream valid JPEG bytes (normal + ?nocache=1).
    for att_id in manifest["attachment_ids"][:5]:
        att_resp = client.get(f"/api/attachments/{att_id}")
        assert att_resp.status_code == 200
        assert att_resp.headers["content-type"] == "image/jpeg"
        assert len(att_resp.content) > 10_000

        nocache_resp = client.get(f"/api/attachments/{att_id}?nocache=1")
        assert nocache_resp.status_code == 200
        assert nocache_resp.headers.get("cache-control") == "no-store"

    # Full-text search across every manifest search term and official KPIs return live data.
    search_resp = client.get("/api/posts?q=wifi&category=wifi_it")
    assert search_resp.status_code == 200
    assert search_resp.json()["total"] > 0

    for term in manifest["search_terms"]:
        term_resp = client.get("/api/posts", params={"q": term})
        assert term_resp.status_code == 200
        assert term_resp.json()["total"] > 0, f"Expected search hits for term {term!r}"

    summary_resp = client.get("/api/official/summary", headers=official_headers)
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["total_posts"] == 490  # 500 total - 10 archived
    assert summary["fixed_this_week"] > 0
    assert summary["urgent_unassigned"] > 0
    assert len(summary["top_unresolved"]) == 10
    assert sum(point["count"] for point in summary["trend_7d"]) > 0
