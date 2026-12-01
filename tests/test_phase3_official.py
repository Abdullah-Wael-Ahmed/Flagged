"""Phase 3 tests: Official RBAC, triage, cycle-free duplicates, KPI summary, CSV & PDF exports."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timedelta
import io
import socket
import tempfile
import threading

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfReader
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import create_access_token
from app.config import Settings
from app.models import (
    AssignedDepartment,
    Post,
    PostCategory,
    PostPriority,
    PostStatus,
    User,
    UserRole,
)
from app.schemas import ANONYMOUS_AUTHOR_NAME
from app.services.report_service import PostFilters, stream_posts_csv
from tests.conftest import create_test_post, create_test_user


def _auth_headers(user: User, test_settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user, test_settings)}"}


def _forbid_tempfiles(monkeypatch: pytest.MonkeyPatch) -> None:
    def _deny(*_args, **_kwargs):
        raise AssertionError("Temporary file creation is forbidden during report exports")

    for attr in ("TemporaryFile", "NamedTemporaryFile", "SpooledTemporaryFile", "mkstemp"):
        monkeypatch.setattr(tempfile, attr, _deny)


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_official_endpoints_rbac(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Guests receive 401 and students receive 403 on all /api/official/* endpoints."""
    student = create_test_user(db_session, email="student@campus.test", role=UserRole.STUDENT)
    official = create_test_user(
        db_session,
        email="official@campus.test",
        role=UserRole.OFFICIAL,
        department=AssignedDepartment.IT.value,
    )
    post = create_test_post(db_session, author_id=student.id)

    requests_to_check = (
        ("PATCH", f"/api/official/posts/{post.id}/triage", {"status": "under_review"}),
        ("GET", "/api/official/summary", None),
        ("GET", "/api/official/export.csv", None),
        ("GET", "/api/official/export.pdf", None),
    )

    for method, url, payload in requests_to_check:
        guest_resp = client.request(method, url, json=payload)
        assert guest_resp.status_code == 401
        assert guest_resp.headers.get("X-Served-By") == socket.gethostname()

        student_resp = client.request(
            method,
            url,
            headers=_auth_headers(student, test_settings),
            json=payload,
        )
        assert student_resp.status_code == 403
        assert student_resp.headers.get("X-Served-By") == socket.gethostname()

        official_resp = client.request(
            method,
            url,
            headers=_auth_headers(official, test_settings),
            json=payload,
        )
        assert official_resp.status_code == 200
        assert official_resp.headers.get("X-Served-By") == socket.gethostname()


def test_triage_partial_updates_and_enum_validation(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Official triage persists partial updates, preserves anonymity, and rejects bad inputs."""
    student = create_test_user(db_session, full_name="Secret Student", email="s@campus.test")
    official = create_test_user(
        db_session,
        full_name="IT Lead",
        email="o@campus.test",
        role=UserRole.OFFICIAL,
        department=AssignedDepartment.IT.value,
    )
    headers = _auth_headers(official, test_settings)

    post = create_test_post(
        db_session,
        author_id=student.id,
        title="Router Offline",
        is_anonymous=True,
    )
    initial_updated_at = post.updated_at

    # Missing post -> 404
    assert (
        client.patch(
            "/api/official/posts/999999/triage",
            headers=headers,
            json={"status": "in_progress"},
        ).status_code
        == 404
    )

    # Partial update on status + priority + department + note
    resp = client.patch(
        f"/api/official/posts/{post.id}/triage",
        headers=headers,
        json={
            "status": "in_progress",
            "priority": "urgent",
            "assigned_department": "IT",
            "official_note": "  Replacing access point on 3F.  ",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "in_progress"
    assert body["priority"] == "urgent"
    assert body["assigned_department"] == "IT"
    assert body["official_note"] == "Replacing access point on 3F."
    assert body["is_archived"] is False
    assert body["author_name"] == ANONYMOUS_AUTHOR_NAME
    assert "author_id" not in body

    db_session.expire_all()
    refreshed = db_session.get(Post, post.id)
    assert refreshed is not None
    assert refreshed.updated_at >= initial_updated_at

    # Clear nullable fields (assigned_department=None, official_note="   ")
    cleared = client.patch(
        f"/api/official/posts/{post.id}/triage",
        headers=headers,
        json={"assigned_department": None, "official_note": "   "},
    )
    assert cleared.status_code == 200
    assert cleared.json()["assigned_department"] is None
    assert cleared.json()["official_note"] is None

    # Invalid enum values and explicit nulls on non-nullable fields -> 422
    for bad_payload in (
        {"status": "not_a_status"},
        {"priority": "extreme"},
        {"assigned_department": "Unknown Dept"},
        {"status": None},
        {"priority": None},
        {"is_archived": None},
    ):
        bad_resp = client.patch(
            f"/api/official/posts/{post.id}/triage",
            headers=headers,
            json=bad_payload,
        )
        assert bad_resp.status_code == 422


def test_duplicate_linking_auto_closes_by_default(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Setting duplicate_of_id without status auto-closes the child and exposes duplicate_of."""
    student = create_test_user(db_session, email="dup_stu@campus.test")
    official = create_test_user(
        db_session,
        email="dup_off@campus.test",
        role=UserRole.OFFICIAL,
    )
    parent = create_test_post(
        db_session,
        author_id=student.id,
        title="Campus Wi-Fi Outage",
        status=PostStatus.IN_PROGRESS,
    )
    child = create_test_post(
        db_session,
        author_id=student.id,
        title="No internet in Building B",
        status=PostStatus.OPEN,
    )

    triage_resp = client.patch(
        f"/api/official/posts/{child.id}/triage",
        headers=_auth_headers(official, test_settings),
        json={"duplicate_of_id": parent.id},
    )
    assert triage_resp.status_code == 200
    triage_json = triage_resp.json()
    assert triage_json["duplicate_of_id"] == parent.id
    assert triage_json["status"] == "closed"
    assert triage_json["duplicate_of"] == {
        "id": parent.id,
        "title": "Campus Wi-Fi Outage",
        "status": "in_progress",
    }

    public_detail = client.get(f"/api/posts/{child.id}")
    assert public_detail.status_code == 200
    assert public_detail.json()["status"] == "closed"
    assert public_detail.json()["duplicate_of"] == {
        "id": parent.id,
        "title": "Campus Wi-Fi Outage",
        "status": "in_progress",
    }


def test_duplicate_linking_respects_explicit_status(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Setting duplicate_of_id alongside an explicit status keeps that explicit status."""
    student = create_test_user(db_session, email="exp_stu@campus.test")
    official = create_test_user(
        db_session,
        email="exp_off@campus.test",
        role=UserRole.OFFICIAL,
    )
    parent = create_test_post(db_session, author_id=student.id, title="Primary Issue")
    child = create_test_post(db_session, author_id=student.id, title="Secondary Issue")

    resp = client.patch(
        f"/api/official/posts/{child.id}/triage",
        headers=_auth_headers(official, test_settings),
        json={"duplicate_of_id": parent.id, "status": "under_review"},
    )
    assert resp.status_code == 200
    assert resp.json()["duplicate_of_id"] == parent.id
    assert resp.json()["status"] == "under_review"

    # Re-sending the same unchanged duplicate_of_id without status does not re-close the post
    followup = client.patch(
        f"/api/official/posts/{child.id}/triage",
        headers=_auth_headers(official, test_settings),
        json={"duplicate_of_id": parent.id, "official_note": "Investigating root cause."},
    )
    assert followup.status_code == 200
    assert followup.json()["duplicate_of_id"] == parent.id
    assert followup.json()["status"] == "under_review"
    assert followup.json()["official_note"] == "Investigating root cause."


def test_duplicate_linking_validation_and_cycles(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Rejects self-links, 2-node/3-node cycles, archived/missing targets, and allows clearing."""
    student = create_test_user(db_session, email="cyc_stu@campus.test")
    official = create_test_user(
        db_session,
        email="cyc_off@campus.test",
        role=UserRole.OFFICIAL,
    )
    headers = _auth_headers(official, test_settings)

    post_a = create_test_post(db_session, author_id=student.id, title="Post A")
    post_b = create_test_post(db_session, author_id=student.id, title="Post B")
    post_c = create_test_post(db_session, author_id=student.id, title="Post C")
    archived = create_test_post(
        db_session,
        author_id=student.id,
        title="Archived Target",
        is_archived=True,
    )

    # Self-link rejected
    assert (
        client.patch(
            f"/api/official/posts/{post_a.id}/triage",
            headers=headers,
            json={"duplicate_of_id": post_a.id},
        ).status_code
        == 422
    )

    # Non-existent target rejected (404 or 422)
    assert (
        client.patch(
            f"/api/official/posts/{post_a.id}/triage",
            headers=headers,
            json={"duplicate_of_id": 999999},
        ).status_code
        in {404, 422}
    )

    # Archived target rejected
    assert (
        client.patch(
            f"/api/official/posts/{post_a.id}/triage",
            headers=headers,
            json={"duplicate_of_id": archived.id},
        ).status_code
        == 422
    )

    # 2-node cycle: A -> B succeeds, then B -> A fails (422)
    assert (
        client.patch(
            f"/api/official/posts/{post_a.id}/triage",
            headers=headers,
            json={"duplicate_of_id": post_b.id},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/official/posts/{post_b.id}/triage",
            headers=headers,
            json={"duplicate_of_id": post_a.id},
        ).status_code
        == 422
    )

    # 3-node transitive cycle: C -> A (so C -> A -> B), then B -> C fails (422)
    assert (
        client.patch(
            f"/api/official/posts/{post_c.id}/triage",
            headers=headers,
            json={"duplicate_of_id": post_a.id},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/official/posts/{post_b.id}/triage",
            headers=headers,
            json={"duplicate_of_id": post_c.id},
        ).status_code
        == 422
    )

    # Clearing duplicate_of_id: null succeeds
    cleared = client.patch(
        f"/api/official/posts/{post_c.id}/triage",
        headers=headers,
        json={"duplicate_of_id": None, "status": "open"},
    )
    assert cleared.status_code == 200
    assert cleared.json()["duplicate_of_id"] is None
    assert cleared.json()["duplicate_of"] is None
    assert cleared.json()["status"] == "open"


def test_archiving_hides_from_public_and_students(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Archiving via triage hides posts from guests/students but remains visible to officials."""
    student = create_test_user(db_session, email="arch_stu@campus.test")
    official = create_test_user(
        db_session,
        email="arch_off@campus.test",
        role=UserRole.OFFICIAL,
    )
    post = create_test_post(db_session, author_id=student.id, title="Spam Report")

    archive_resp = client.patch(
        f"/api/official/posts/{post.id}/triage",
        headers=_auth_headers(official, test_settings),
        json={"is_archived": True},
    )
    assert archive_resp.status_code == 200
    assert archive_resp.json()["is_archived"] is True

    # Guest & student cannot see archived post in feed or detail
    assert client.get("/api/posts").json()["total"] == 0
    assert client.get(f"/api/posts/{post.id}").status_code == 404
    assert (
        client.get(
            "/api/posts",
            params={"include_archived": "true"},
            headers=_auth_headers(student, test_settings),
        ).json()["total"]
        == 0
    )
    assert (
        client.get(
            f"/api/posts/{post.id}",
            headers=_auth_headers(student, test_settings),
        ).status_code
        == 404
    )

    # Official sees archived post when include_archived=true
    off_feed = client.get(
        "/api/posts",
        params={"include_archived": "true"},
        headers=_auth_headers(official, test_settings),
    ).json()
    assert [item["id"] for item in off_feed["items"]] == [post.id]
    assert (
        client.get(
            f"/api/posts/{post.id}",
            headers=_auth_headers(official, test_settings),
        ).status_code
        == 200
    )

    # Unarchiving restores public visibility
    unarchive_resp = client.patch(
        f"/api/official/posts/{post.id}/triage",
        headers=_auth_headers(official, test_settings),
        json={"is_archived": False},
    )
    assert unarchive_resp.status_code == 200
    assert client.get(f"/api/posts/{post.id}").status_code == 200


def test_official_summary_kpis(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """GET /api/official/summary returns accurate live SQL KPIs, top-10, and 7-day trend."""
    student = create_test_user(db_session, email="kpi_stu@campus.test")
    official = create_test_user(
        db_session,
        email="kpi_off@campus.test",
        role=UserRole.OFFICIAL,
    )

    # Align synthetic timestamps with PostgreSQL server clock (UTC in local postgres:16).
    db_now: datetime = db_session.scalar(select(func.now())).replace(tzinfo=None)
    today_start = db_now.replace(hour=10, minute=0, second=0, microsecond=0)

    specs = [
        # 12 unresolved posts so top-10 picks highest 10 by vote_count
        # 2 of these are urgent + unassigned + unresolved
        ("Unres Urgent Unassigned 1", PostCategory.WIFI_IT, PostStatus.OPEN, PostPriority.URGENT, None, 100, 0, 0),
        ("Unres Urgent Unassigned 2", PostCategory.LABS, PostStatus.IN_PROGRESS, PostPriority.URGENT, None, 90, 1, 1),
        ("Unres Urgent Assigned", PostCategory.WIFI_IT, PostStatus.UNDER_REVIEW, PostPriority.URGENT, "IT", 80, 1, 1),
        ("Unres High IT", PostCategory.WIFI_IT, PostStatus.OPEN, PostPriority.HIGH, "IT", 70, 2, 2),
        ("Unres High Facilities", PostCategory.FACILITIES, PostStatus.IN_PROGRESS, PostPriority.HIGH, "Facilities", 60, 2, 2),
        ("Unres Med Academics", PostCategory.ACADEMICS, PostStatus.OPEN, PostPriority.MEDIUM, "Academic Affairs", 50, 3, 3),
        ("Unres Med Services", PostCategory.CAMPUS_SERVICES, PostStatus.UNDER_REVIEW, PostPriority.MEDIUM, "Campus Services", 40, 4, 4),
        ("Unres Low Affairs", PostCategory.ACADEMICS, PostStatus.OPEN, PostPriority.LOW, "Student Affairs", 30, 5, 5),
        ("Unres Low Unassigned", PostCategory.LABS, PostStatus.OPEN, PostPriority.LOW, None, 20, 6, 6),
        ("Unres Tenth", PostCategory.LABS, PostStatus.OPEN, PostPriority.MEDIUM, "IT", 10, 6, 6),
        ("Unres Eleventh (Excluded from top10)", PostCategory.LABS, PostStatus.OPEN, PostPriority.LOW, None, 5, 9, 9),
        ("Unres Twelfth (Excluded from top10)", PostCategory.FACILITIES, PostStatus.OPEN, PostPriority.LOW, None, 2, 9, 9),
        # Fixed within last 7 days (urgent+unassigned but RESOLVED -> must NOT count as urgent_unassigned)
        ("Fixed Recent 1", PostCategory.WIFI_IT, PostStatus.FIXED, PostPriority.URGENT, None, 250, 10, 2),
        ("Fixed Recent 2", PostCategory.FACILITIES, PostStatus.FIXED, PostPriority.HIGH, "Facilities", 180, 8, 5),
        # Fixed older than 7 days -> must NOT count toward fixed_this_week
        ("Fixed Old", PostCategory.LABS, PostStatus.FIXED, PostPriority.MEDIUM, "IT", 300, 15, 10),
        # Closed -> resolved, must NOT appear in top_unresolved or urgent_unassigned
        ("Closed Urgent Unassigned", PostCategory.CAMPUS_SERVICES, PostStatus.CLOSED, PostPriority.URGENT, None, 500, 0, 0),
    ]

    created_posts: list[Post] = []
    for title, category, status_val, priority_val, dept, votes, created_ago, updated_ago in specs:
        post = create_test_post(
            db_session,
            author_id=student.id,
            title=title,
            category=category,
            status=status_val,
            priority=priority_val,
            assigned_department=dept,
        )
        post.vote_count = votes
        post.created_at = today_start - timedelta(days=created_ago)
        post.updated_at = today_start - timedelta(days=updated_ago)
        created_posts.append(post)

    # Archived post with huge votes & urgent unassigned: excluded from ALL summary metrics
    archived = create_test_post(
        db_session,
        author_id=student.id,
        title="Archived Urgent",
        category=PostCategory.WIFI_IT,
        status=PostStatus.OPEN,
        priority=PostPriority.URGENT,
        assigned_department=None,
        is_archived=True,
    )
    archived.vote_count = 9999
    archived.created_at = today_start
    archived.updated_at = today_start
    db_session.commit()

    resp = client.get("/api/official/summary", headers=_auth_headers(official, test_settings))
    assert resp.status_code == 200
    summary = resp.json()

    assert summary["total_posts"] == 16
    assert summary["by_status"] == {
        "open": 8,
        "under_review": 2,
        "in_progress": 2,
        "fixed": 3,
        "closed": 1,
    }
    assert summary["by_category"] == {
        "labs": 5,
        "wifi_it": 4,
        "facilities": 3,
        "academics": 2,
        "campus_services": 2,
    }
    assert summary["by_priority"] == {
        "low": 4,
        "medium": 4,
        "high": 3,
        "urgent": 5,
    }
    assert summary["by_department"] == {
        "IT": 4,
        "Facilities": 2,
        "Student Affairs": 1,
        "Academic Affairs": 1,
        "Campus Services": 1,
        "Unassigned": 7,
    }
    assert summary["fixed_this_week"] == 2
    assert summary["urgent_unassigned"] == 2

    top = summary["top_unresolved"]
    assert len(top) == 10
    assert [item["vote_count"] for item in top] == [100, 90, 80, 70, 60, 50, 40, 30, 20, 10]
    assert all(item["status"] in {"open", "under_review", "in_progress"} for item in top)

    # 7-day trend: [D-6, D-5, D-4, D-3, D-2, D-1, D-0]
    # Days ago counts: 6->2, 5->1, 4->1, 3->1, 2->2, 1->2, 0->2
    trend = summary["trend_7d"]
    assert len(trend) == 7
    assert [point["count"] for point in trend] == [2, 1, 1, 1, 2, 2, 2]
    assert trend == sorted(trend, key=lambda point: point["date"])


def test_export_csv_filtering_uncapped_and_anonymity(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """export.csv streams all matching rows uncapped, filters accurately, and masks anonymity."""
    public_student = create_test_user(db_session, full_name="Public Alice", email="alice@campus.test")
    anon_student = create_test_user(db_session, full_name="Hidden Bob", email="bob@campus.test")
    official = create_test_user(
        db_session,
        full_name="Official Export",
        email="exp_lead@campus.test",
        role=UserRole.OFFICIAL,
    )

    for idx in range(130):
        is_anon = idx % 3 == 0
        category = PostCategory.WIFI_IT if idx % 2 == 0 else PostCategory.LABS
        post_status = PostStatus.OPEN if idx < 90 else PostStatus.FIXED
        post = create_test_post(
            db_session,
            author_id=anon_student.id if is_anon else public_student.id,
            title=f"CSV Issue {idx:03d}",
            description=f"Detailed campus issue {'eduroam' if idx % 5 == 0 else 'hardware'} #{idx}",
            category=category,
            status=post_status,
            is_anonymous=is_anon,
        )
        post.vote_count = idx

    archived = create_test_post(
        db_session,
        author_id=public_student.id,
        title="Archived CSV Issue",
        category=PostCategory.WIFI_IT,
        is_archived=True,
    )
    archived.vote_count = 9999
    db_session.commit()

    _forbid_tempfiles(monkeypatch)

    # Confirm server-side cursor streaming yields incrementally in batches
    chunks = list(stream_posts_csv(db_session, PostFilters()))
    assert len(chunks) >= 4  # header + at least 3 row batches for 130 rows

    headers = _auth_headers(official, test_settings)

    # Uncapped streaming export of all 130 non-archived posts (>100)
    full_resp = client.get("/api/official/export.csv", headers=headers)
    assert full_resp.status_code == 200
    assert full_resp.headers["content-type"].startswith("text/csv")
    assert 'filename="flagged_issues.csv"' in full_resp.headers.get("content-disposition", "")

    rows = list(csv.DictReader(io.StringIO(full_resp.text)))
    assert len(rows) == 130
    assert rows[0]["title"] == "CSV Issue 129"
    assert all(row["title"] != "Archived CSV Issue" for row in rows)
    assert all("author_id" not in row and "email" not in row for row in rows)
    assert all(row["author_name"] != "Hidden Bob" for row in rows)
    assert any(row["author_name"] == ANONYMOUS_AUTHOR_NAME for row in rows)
    assert any(row["author_name"] == "Public Alice" for row in rows)

    # Filtered CSV matches GET /api/posts exactly
    filter_params = {"category": "wifi_it", "status": "open", "q": "eduroam"}
    filtered_csv = client.get("/api/official/export.csv", headers=headers, params=filter_params)
    filtered_rows = list(csv.DictReader(io.StringIO(filtered_csv.text)))
    feed_items = client.get("/api/posts", headers=headers, params={**filter_params, "limit": 100}).json()["items"]
    assert [int(r["id"]) for r in filtered_rows] == [item["id"] for item in feed_items]
    assert len(filtered_rows) > 0

    # include_archived=true includes archived post
    with_arch = client.get(
        "/api/official/export.csv",
        headers=headers,
        params={"include_archived": "true"},
    )
    arch_rows = list(csv.DictReader(io.StringIO(with_arch.text)))
    assert len(arch_rows) == 131
    assert arch_rows[0]["title"] == "Archived CSV Issue"


def test_export_pdf_structure_cap_and_anonymity(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """export.pdf generates in-memory PDF with 100% KPIs, capped table, and anonymity."""
    public_student = create_test_user(db_session, full_name="Visible Clara", email="clara@campus.test")
    anon_student = create_test_user(db_session, full_name="Secret Identity Name", email="secret@campus.test")
    official = create_test_user(
        db_session,
        full_name="PDF Official",
        email="pdf_off@campus.test",
        role=UserRole.OFFICIAL,
    )

    for rank in range(1, 129):
        is_anon = rank >= 120
        title = f"PDF Issue Rank {rank:03d} & <Check>"
        post = create_test_post(
            db_session,
            author_id=anon_student.id if is_anon else public_student.id,
            title=title,
            category=PostCategory.WIFI_IT if rank % 2 == 0 else PostCategory.LABS,
            status=PostStatus.OPEN if rank % 3 else PostStatus.FIXED,
            priority=PostPriority.URGENT if rank > 110 else PostPriority.MEDIUM,
            is_anonymous=is_anon,
        )
        post.vote_count = rank

    # Archived post excluded unless include_archived=true
    archived = create_test_post(
        db_session,
        author_id=public_student.id,
        title="Archived PDF Secret",
        is_archived=True,
    )
    archived.vote_count = 5000
    db_session.commit()

    _forbid_tempfiles(monkeypatch)

    headers = _auth_headers(official, test_settings)

    # Reject out-of-range limits
    assert client.get("/api/official/export.pdf", headers=headers, params={"limit": 501}).status_code == 422
    assert client.get("/api/official/export.pdf", headers=headers, params={"limit": 0}).status_code == 422

    # Default limit=100 across 128 matching rows
    pdf_resp = client.get("/api/official/export.pdf", headers=headers)
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert 'filename="flagged_report.pdf"' in pdf_resp.headers.get("content-disposition", "")
    assert pdf_resp.content.startswith(b"%PDF-")

    full_text = _extract_pdf_text(pdf_resp.content)
    assert "Flagged — Campus Issue Status Report" in full_text
    assert f"Served by: {socket.gethostname()}" in full_text
    assert "Total Matched: 128" in full_text
    assert "Priority Breakdown" in full_text
    assert "Showing 100 of 128" in full_text
    assert ANONYMOUS_AUTHOR_NAME in full_text
    assert "Secret Identity Name" not in full_text
    assert "Archived PDF Secret" not in full_text
    # Highest-voted item (rank 128) and rank 29 (100th item) present; rank 28 (101st item) capped out
    assert "PDF Issue Rank 128" in full_text
    assert "PDF Issue Rank 029" in full_text
    assert "PDF Issue Rank 028" not in full_text

    # Custom ?limit=15 caps detail rows at 15 while KPI total still reflects all 128 rows
    limited_resp = client.get("/api/official/export.pdf", headers=headers, params={"limit": 15})
    assert limited_resp.status_code == 200
    limited_text = _extract_pdf_text(limited_resp.content)
    assert "Total Matched: 128" in limited_text
    assert "Showing 15 of 128" in limited_text
    assert "PDF Issue Rank 128" in limited_text
    assert "PDF Issue Rank 114" in limited_text
    assert "PDF Issue Rank 113" not in limited_text

    # Filtered PDF respects category filter
    filtered_resp = client.get(
        "/api/official/export.pdf",
        headers=headers,
        params={"category": "labs"},
    )
    assert filtered_resp.status_code == 200
    filtered_text = _extract_pdf_text(filtered_resp.content)
    assert "category=labs" in filtered_text
    assert "Total Matched: 64" in filtered_text
    assert "PDF Issue Rank 127" in filtered_text
    assert "PDF Issue Rank 128" not in filtered_text


def test_concurrent_duplicate_linking_prevents_cycles(
    app: FastAPI,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Simultaneous A->B and B->A duplicate triage requests never commit a 2-node cycle."""
    student = create_test_user(db_session, email="race_dup_stu@campus.test")
    official = create_test_user(
        db_session,
        email="race_dup_off@campus.test",
        role=UserRole.OFFICIAL,
    )
    headers = _auth_headers(official, test_settings)

    for round_idx in range(5):
        post_a = create_test_post(db_session, author_id=student.id, title=f"Race A {round_idx}")
        post_b = create_test_post(db_session, author_id=student.id, title=f"Race B {round_idx}")
        barrier = threading.Barrier(2)

        def link_worker(source_id: int, target_id: int) -> int:
            with TestClient(app) as thread_client:
                barrier.wait()
                resp = thread_client.patch(
                    f"/api/official/posts/{source_id}/triage",
                    headers=headers,
                    json={"duplicate_of_id": target_id},
                )
                return resp.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(link_worker, post_a.id, post_b.id)
            f2 = pool.submit(link_worker, post_b.id, post_a.id)
            statuses = sorted([f1.result(), f2.result()])

        assert statuses == [200, 422]

        db_session.expire_all()
        refreshed_a = db_session.get(Post, post_a.id)
        refreshed_b = db_session.get(Post, post_b.id)
        assert refreshed_a is not None and refreshed_b is not None
        assert not (
            refreshed_a.duplicate_of_id == post_b.id
            and refreshed_b.duplicate_of_id == post_a.id
        )


def test_openapi_documents_official_endpoints(client: TestClient) -> None:
    """Swagger /openapi.json documents all 4 Phase 3 official endpoints."""
    spec = client.get("/openapi.json").json()
    paths = spec["paths"]
    for expected in (
        "/api/official/posts/{post_id}/triage",
        "/api/official/summary",
        "/api/official/export.csv",
        "/api/official/export.pdf",
    ):
        assert expected in paths
