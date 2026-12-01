"""Phase 2 tests: posts CRUD, anonymity masking, TSVECTOR search, votes, and comments."""

from __future__ import annotations

from datetime import datetime, timedelta
import io

from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import create_access_token, hash_password
from app.config import Settings
from app.models import Comment, Post, PostCategory, PostPriority, PostStatus, User, UserRole, Vote
from app.schemas import ANONYMOUS_AUTHOR_NAME
from tests.conftest import create_test_attachment, create_test_post, create_test_user


def _auth_headers(user: User, test_settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user, test_settings)}"}


def _make_png_bytes(width: int = 80, height: int = 60) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (30, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


def test_create_post_requires_auth(client: TestClient) -> None:
    """Guests receive 401 for both JSON and multipart POST /api/posts."""
    json_resp = client.post(
        "/api/posts",
        json={
            "title": "No Wi-Fi",
            "description": "Router offline",
            "category": "wifi_it",
            "location": "Library 2F",
        },
    )
    assert json_resp.status_code == 401

    multipart_resp = client.post(
        "/api/posts",
        data={
            "title": "No Wi-Fi",
            "description": "Router offline",
            "category": "wifi_it",
            "location": "Library 2F",
        },
        files={"photo": ("test.png", _make_png_bytes(), "image/png")},
    )
    assert multipart_resp.status_code == 401


def test_create_post_json_and_multipart(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Authenticated users can create posts via JSON or multipart/form-data with photo."""
    student = create_test_user(
        db_session,
        full_name="Maya Lin",
        email="maya@campus.test",
        password_hash=hash_password("Pass1234!", rounds=4),
    )
    headers = _auth_headers(student, test_settings)

    json_resp = client.post(
        "/api/posts",
        headers=headers,
        json={
            "title": "Broken Lab PC #4",
            "description": "Blue-screens on login.",
            "category": "labs",
            "location": "Engineering Lab 4",
            "is_anonymous": False,
        },
    )
    assert json_resp.status_code == 201
    json_body = json_resp.json()
    assert json_body["title"] == "Broken Lab PC #4"
    assert json_body["author_id"] == student.id
    assert json_body["author_name"] == "Maya Lin"
    assert json_body["is_owner"] is True
    assert json_body["status"] == "open"
    assert json_body["priority"] == "medium"
    assert json_body["attachment_url"] is None
    assert json_body["attachment"] is None

    mp_resp = client.post(
        "/api/posts",
        headers=headers,
        data={
            "title": "Ceiling leak in hallway",
            "description": "Water dripping near lockers.",
            "category": "facilities",
            "location": "Science Wing 1F",
            "is_anonymous": "false",
        },
        files={"photo": ("leak.png", _make_png_bytes(200, 100), "image/png")},
    )
    assert mp_resp.status_code == 201
    mp_body = mp_resp.json()
    assert mp_body["attachment"] is not None
    assert mp_body["attachment_url"] == f"/api/attachments/{mp_body['attachment']['id']}"
    assert mp_body["attachment"]["width"] == 200
    assert mp_body["attachment"]["height"] == 100


def test_anonymity_masking_for_all_roles(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Anonymous posts hide author_name & omit author_id for guest, other student, author, and official."""
    author = create_test_user(db_session, full_name="Secret Author", email="author@campus.test")
    other_student = create_test_user(db_session, full_name="Other Student", email="other@campus.test")
    official = create_test_user(
        db_session,
        full_name="Dean Official",
        email="official@campus.test",
        role=UserRole.OFFICIAL,
        department="IT",
    )

    create_resp = client.post(
        "/api/posts",
        headers=_auth_headers(author, test_settings),
        json={
            "title": "Anonymous grade concern",
            "description": "Exam room clocks were off by 10 minutes.",
            "category": "academics",
            "location": "Hall 301",
            "is_anonymous": True,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["author_name"] == ANONYMOUS_AUTHOR_NAME
    assert "author_id" not in created
    assert created["is_owner"] is True

    post_id = created["id"]

    viewer_expectations = [
        ({}, False),
        (_auth_headers(other_student, test_settings), False),
        (_auth_headers(author, test_settings), True),
        (_auth_headers(official, test_settings), False),
    ]
    for headers, expected_owner in viewer_expectations:
        detail = client.get(f"/api/posts/{post_id}", headers=headers)
        assert detail.status_code == 200
        detail_json = detail.json()
        assert detail_json["author_name"] == ANONYMOUS_AUTHOR_NAME
        assert "author_id" not in detail_json
        assert detail_json["is_owner"] is expected_owner

        feed = client.get("/api/posts", headers=headers)
        assert feed.status_code == 200
        item = feed.json()["items"][0]
        assert item["author_name"] == ANONYMOUS_AUTHOR_NAME
        assert "author_id" not in item
        assert item["is_owner"] is expected_owner


def test_full_text_search_tsv(client: TestClient, db_session: Session) -> None:
    """GET /api/posts?q=... searches across title, description, and location via search_tsv."""
    user = create_test_user(db_session)
    p1 = create_test_post(
        db_session,
        author_id=user.id,
        title="Projector flickering",
        description="Cable sparks near podium",
        location="Main Hall",
    )
    p2 = create_test_post(
        db_session,
        author_id=user.id,
        title="Drafty window",
        description="Cold air inside study lounge",
        location="North Auditorium",
    )

    for term, expected_id in (("projector", p1.id), ("sparks", p1.id), ("auditorium", p2.id)):
        resp = client.get("/api/posts", params={"q": term})
        assert resp.status_code == 200
        items = resp.json()["items"]
        assert [item["id"] for item in items] == [expected_id]


def test_feed_filters_sorts_and_archived_visibility(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Filters, sorts, and archived-post access rules behave accurately across roles."""
    student = create_test_user(db_session, email="s@campus.test")
    official = create_test_user(
        db_session,
        email="o@campus.test",
        role=UserRole.OFFICIAL,
        department="IT",
    )

    now = datetime(2026, 11, 1, 12, 0, 0)
    p_top = create_test_post(
        db_session,
        author_id=student.id,
        title="Wi-Fi Down",
        category=PostCategory.WIFI_IT,
        status=PostStatus.IN_PROGRESS,
        priority=PostPriority.URGENT,
        assigned_department="IT",
    )
    p_top.vote_count = 50
    p_top.comment_count = 2
    p_top.created_at = now - timedelta(days=2)

    p_discussed = create_test_post(
        db_session,
        author_id=student.id,
        title="Lab Mice Missing",
        category=PostCategory.LABS,
        status=PostStatus.OPEN,
        priority=PostPriority.HIGH,
        assigned_department="IT",
    )
    p_discussed.vote_count = 10
    p_discussed.comment_count = 30
    p_discussed.created_at = now - timedelta(days=1)

    p_newest = create_test_post(
        db_session,
        author_id=student.id,
        title="Cafe Queue Long",
        category=PostCategory.CAMPUS_SERVICES,
        status=PostStatus.OPEN,
        priority=PostPriority.LOW,
    )
    p_newest.vote_count = 5
    p_newest.comment_count = 0
    p_newest.created_at = now

    p_archived = create_test_post(
        db_session,
        author_id=student.id,
        title="Spam Post",
        category=PostCategory.WIFI_IT,
        is_archived=True,
    )
    p_archived.vote_count = 999
    db_session.commit()

    # Sorts exclude archived for guests & students even if include_archived=true
    for sort_name, expected_order in (
        ("top", [p_top.id, p_discussed.id, p_newest.id]),
        ("newest", [p_newest.id, p_discussed.id, p_top.id]),
        ("discussed", [p_discussed.id, p_top.id, p_newest.id]),
    ):
        resp = client.get(
            "/api/posts",
            params={"sort": sort_name, "include_archived": "true"},
            headers=_auth_headers(student, test_settings),
        )
        assert resp.status_code == 200
        assert [item["id"] for item in resp.json()["items"]] == expected_order

    # Combined filters + invalid department enum rejected
    filtered = client.get(
        "/api/posts",
        params={"department": "IT", "status": "in_progress", "priority": "urgent", "category": "wifi_it"},
    )
    assert [item["id"] for item in filtered.json()["items"]] == [p_top.id]
    assert client.get("/api/posts", params={"department": "NonexistentDept"}).status_code == 422

    # Archived duplicate_of parent is hidden from guests/students, visible to officials
    linked_child = create_test_post(
        db_session,
        author_id=student.id,
        title="Child Linked to Archived Parent",
        duplicate_of_id=p_archived.id,
    )
    assert client.get(f"/api/posts/{linked_child.id}").json()["duplicate_of"] is None
    assert (
        client.get(
            f"/api/posts/{linked_child.id}",
            headers=_auth_headers(student, test_settings),
        ).json()["duplicate_of"]
        is None
    )
    off_child = client.get(
        f"/api/posts/{linked_child.id}",
        headers=_auth_headers(official, test_settings),
    ).json()
    assert off_child["duplicate_of"]["id"] == p_archived.id

    # Archived visibility: 404 for guest/student, visible for official
    assert client.get(f"/api/posts/{p_archived.id}").status_code == 404
    assert (
        client.get(
            f"/api/posts/{p_archived.id}",
            headers=_auth_headers(student, test_settings),
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/posts/{p_archived.id}",
            headers=_auth_headers(official, test_settings),
        ).status_code
        == 200
    )
    off_list = client.get(
        "/api/posts",
        params={"include_archived": "true"},
        headers=_auth_headers(official, test_settings),
    )
    assert any(item["id"] == p_archived.id for item in off_list.json()["items"])


def test_pagination_math_and_limits(client: TestClient, db_session: Session) -> None:
    """Pagination fields (total, next_offset, has_more) and limit bounds work accurately."""
    user = create_test_user(db_session)
    for idx in range(25):
        post = create_test_post(db_session, author_id=user.id, title=f"Issue {idx}")
        post.vote_count = 25 - idx
    db_session.commit()

    page1 = client.get("/api/posts", params={"limit": 10, "offset": 0}).json()
    assert set(page1.keys()) == {"items", "total", "next_offset", "has_more"}
    assert len(page1["items"]) == 10
    assert page1["total"] == 25
    assert page1["next_offset"] == 10
    assert page1["has_more"] is True

    page3 = client.get("/api/posts", params={"limit": 10, "offset": 20}).json()
    assert len(page3["items"]) == 5
    assert page3["total"] == 25
    assert page3["next_offset"] is None
    assert page3["has_more"] is False

    assert client.get("/api/posts", params={"limit": 101}).status_code == 422
    assert client.get("/api/posts", params={"limit": 0}).status_code == 422
    assert client.get("/api/posts", params={"offset": -1}).status_code == 422


def test_patch_post_ownership_status_and_official_override(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """PATCH /api/posts/{id} enforces author + open-status guard and allows official override."""
    author = create_test_user(db_session, email="a@campus.test")
    other = create_test_user(db_session, email="b@campus.test")
    official = create_test_user(db_session, email="o@campus.test", role=UserRole.OFFICIAL)

    post = create_test_post(db_session, author_id=author.id, title="Original Title")

    # Guest & non-author forbidden
    assert client.patch(f"/api/posts/{post.id}", json={"title": "Hack"}).status_code == 401
    assert (
        client.patch(
            f"/api/posts/{post.id}",
            headers=_auth_headers(other, test_settings),
            json={"title": "Hack"},
        ).status_code
        == 403
    )

    # Null non-nullable field rejected
    assert (
        client.patch(
            f"/api/posts/{post.id}",
            headers=_auth_headers(author, test_settings),
            json={"title": None},
        ).status_code
        == 422
    )

    # Author edits while open
    edited = client.patch(
        f"/api/posts/{post.id}",
        headers=_auth_headers(author, test_settings),
        json={"title": "Updated Title", "is_anonymous": True},
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "Updated Title"
    assert edited.json()["author_name"] == ANONYMOUS_AUTHOR_NAME

    # Move post to in_progress -> author gets 409 Conflict
    post.status = PostStatus.IN_PROGRESS
    db_session.commit()
    late_edit = client.patch(
        f"/api/posts/{post.id}",
        headers=_auth_headers(author, test_settings),
        json={"title": "Late Edit"},
    )
    assert late_edit.status_code == 409
    assert "edited" in late_edit.json()["detail"]

    # Official can anonymize a non-anonymous post (False -> True)
    public_post = create_test_post(db_session, author_id=author.id, title="Public Post")
    anon_by_official = client.patch(
        f"/api/posts/{public_post.id}",
        headers=_auth_headers(official, test_settings),
        json={"is_anonymous": True},
    )
    assert anon_by_official.status_code == 200
    assert anon_by_official.json()["author_name"] == ANONYMOUS_AUTHOR_NAME
    assert "author_id" not in anon_by_official.json()

    # Official cannot unmask an anonymous post by flipping is_anonymous=False
    unmask_attempt = client.patch(
        f"/api/posts/{post.id}",
        headers=_auth_headers(official, test_settings),
        json={"is_anonymous": False},
    )
    assert unmask_attempt.status_code == 403

    # Official can still edit other fields while anonymity stays intact
    off_edit = client.patch(
        f"/api/posts/{post.id}",
        headers=_auth_headers(official, test_settings),
        json={"title": "Official Cleanup", "is_anonymous": True},
    )
    assert off_edit.status_code == 200
    assert off_edit.json()["title"] == "Official Cleanup"
    assert off_edit.json()["author_name"] == ANONYMOUS_AUTHOR_NAME
    assert "author_id" not in off_edit.json()


def test_delete_post_ownership_status_cascade_and_official_override(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """DELETE /api/posts/{id} hard-deletes with cascades while open or for officials."""
    author = create_test_user(db_session, email="a@campus.test")
    other = create_test_user(db_session, email="b@campus.test")
    official = create_test_user(db_session, email="o@campus.test", role=UserRole.OFFICIAL)

    open_post = create_test_post(db_session, author_id=author.id, title="Deletable")
    create_test_attachment(db_session, post_id=open_post.id)
    db_session.add(Vote(post_id=open_post.id, user_id=other.id))
    db_session.add(Comment(post_id=open_post.id, author_id=other.id, body="Confirm"))
    db_session.commit()

    # Non-author cannot delete
    assert (
        client.delete(
            f"/api/posts/{open_post.id}",
            headers=_auth_headers(other, test_settings),
        ).status_code
        == 403
    )

    # Author deletes open post -> 204 + DB cascades
    del_resp = client.delete(
        f"/api/posts/{open_post.id}",
        headers=_auth_headers(author, test_settings),
    )
    assert del_resp.status_code == 204
    assert db_session.execute(text("SELECT COUNT(*) FROM posts")).scalar_one() == 0
    assert db_session.execute(text("SELECT COUNT(*) FROM attachments")).scalar_one() == 0
    assert db_session.execute(text("SELECT COUNT(*) FROM votes")).scalar_one() == 0
    assert db_session.execute(text("SELECT COUNT(*) FROM comments")).scalar_one() == 0

    # Non-open post cannot be deleted by author, but can by official
    in_progress_post = create_test_post(
        db_session,
        author_id=author.id,
        status=PostStatus.IN_PROGRESS,
    )
    assert (
        client.delete(
            f"/api/posts/{in_progress_post.id}",
            headers=_auth_headers(author, test_settings),
        ).status_code
        == 409
    )
    assert (
        client.delete(
            f"/api/posts/{in_progress_post.id}",
            headers=_auth_headers(official, test_settings),
        ).status_code
        == 204
    )


def test_vote_toggle_and_comments_with_roles(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Voting updates vote_count + has_voted; comments increment comment_count and expose author_role."""
    student = create_test_user(db_session, full_name="Stu One", email="stu@campus.test")
    official = create_test_user(
        db_session,
        full_name="Facilities Lead",
        email="fac@campus.test",
        role=UserRole.OFFICIAL,
        department="Facilities",
    )
    post = create_test_post(db_session, author_id=student.id)

    assert client.post(f"/api/posts/{post.id}/vote").status_code == 401
    assert client.post(f"/api/posts/{post.id}/comments", json={"body": "Hi"}).status_code == 401

    v1 = client.post(f"/api/posts/{post.id}/vote", headers=_auth_headers(student, test_settings))
    assert v1.status_code == 200
    assert v1.json() == {"voted": True, "vote_count": 1}

    # has_voted reflects authenticated viewer
    assert client.get(f"/api/posts/{post.id}", headers=_auth_headers(student, test_settings)).json()["has_voted"] is True
    assert client.get(f"/api/posts/{post.id}", headers=_auth_headers(official, test_settings)).json()["has_voted"] is False
    assert client.get(f"/api/posts/{post.id}").json()["has_voted"] is False

    v2 = client.post(f"/api/posts/{post.id}/vote", headers=_auth_headers(student, test_settings))
    assert v2.status_code == 200
    assert v2.json() == {"voted": False, "vote_count": 0}

    c1 = client.post(
        f"/api/posts/{post.id}/comments",
        headers=_auth_headers(student, test_settings),
        json={"body": "Same issue here!"},
    )
    assert c1.status_code == 201
    assert c1.json()["author_role"] == "student"

    c2 = client.post(
        f"/api/posts/{post.id}/comments",
        headers=_auth_headers(official, test_settings),
        json={"body": "Technician dispatched."},
    )
    assert c2.status_code == 201
    assert c2.json()["author_role"] == "official"
    assert c2.json()["author_name"] == "Facilities Lead"

    detail = client.get(f"/api/posts/{post.id}").json()
    assert detail["comment_count"] == 2
    assert [c["author_role"] for c in detail["comments"]] == ["student", "official"]

    assert (
        client.post(
            f"/api/posts/{post.id}/comments",
            headers=_auth_headers(student, test_settings),
            json={"body": "   "},
        ).status_code
        == 422
    )


def test_swagger_docs_and_openapi_schema(client: TestClient) -> None:
    """Swagger UI /docs and /openapi.json document all Phase 2 endpoints."""
    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200
    assert "text/html" in docs_resp.headers.get("content-type", "")

    openapi_resp = client.get("/openapi.json")
    assert openapi_resp.status_code == 200
    spec = openapi_resp.json()
    paths = spec["paths"]
    for expected_path in (
        "/api/auth/register",
        "/api/auth/login",
        "/api/auth/me",
        "/api/posts",
        "/api/posts/{post_id}",
        "/api/posts/{post_id}/vote",
        "/api/posts/{post_id}/comments",
        "/api/attachments/{attachment_id}",
    ):
        assert expected_path in paths

    post_content = paths["/api/posts"]["post"]["requestBody"]["content"]
    assert "application/json" in post_content
    assert "multipart/form-data" in post_content
