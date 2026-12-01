"""Phase 2 tests: in-memory Pillow resize/EXIF stripping, limits, and ETag/?nocache streaming."""

from __future__ import annotations

from dataclasses import replace
import io
import os
import tempfile

from fastapi.testclient import TestClient
from PIL import Image
import pytest
from sqlalchemy.orm import Session
from starlette import formparsers

from app.auth import create_access_token
from app.config import Settings
from app.main import create_app
from app.models import Attachment
from tests.conftest import create_test_attachment, create_test_post, create_test_user


def _build_exif_jpeg_bytes(width: int = 2400, height: int = 1800) -> bytes:
    """Create an in-memory JPEG carrying Orientation + Camera Make + GPS EXIF tags."""
    img = Image.new("RGB", (width, height), (180, 60, 40))
    exif = Image.Exif()
    # 0x0112 = Orientation (6 = Rotate 90 CW, swapping dimensions after transpose)
    exif[0x0112] = 6
    # 0x010F = Make, 0x0110 = Model
    exif[0x010F] = "CampusTestCam"
    exif[0x0110] = "ModelX"

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80, exif=exif.tobytes())
    return buf.getvalue()


def test_upload_oversized_image_resized_and_exif_stripped(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """2400x1800 JPEG with EXIF is resized <=1200px, oriented, EXIF-stripped, and stored in BYTEA."""
    student = create_test_user(db_session, email="photo@campus.test")
    headers = {"Authorization": f"Bearer {create_access_token(student, test_settings)}"}

    raw_bytes = _build_exif_jpeg_bytes(2400, 1800)
    resp = client.post(
        "/api/posts",
        headers=headers,
        data={
            "title": "Broken Projector",
            "description": "Lens cracked in lecture hall.",
            "category": "academics",
            "location": "Hall 101",
        },
        files={"photo": ("projector.jpg", raw_bytes, "image/jpeg")},
    )
    assert resp.status_code == 201
    body = resp.json()
    att_meta = body["attachment"]
    assert att_meta is not None
    assert att_meta["mime_type"] in {"image/webp", "image/jpeg"}
    assert max(att_meta["width"], att_meta["height"]) == 1200
    # Orientation=6 transposed 2400x1800 -> 1800x2400 -> resized proportionally to 900x1200
    assert (att_meta["width"], att_meta["height"]) == (900, 1200)

    stored = db_session.get(Attachment, att_meta["id"])
    assert stored is not None
    assert stored.size_bytes == len(stored.data)

    dl = client.get(att_meta["url"])
    assert dl.status_code == 200
    with Image.open(io.BytesIO(dl.content)) as downloaded_img:
        assert downloaded_img.size == (900, 1200)
        assert len(downloaded_img.getexif()) == 0


def test_upload_transparent_png_processed_cleanly(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """RGBA PNG images convert cleanly to RGB WebP/JPEG without failing."""
    student = create_test_user(db_session, email="png@campus.test")
    headers = {"Authorization": f"Bearer {create_access_token(student, test_settings)}"}

    buf = io.BytesIO()
    Image.new("RGBA", (600, 400), (255, 0, 0, 128)).save(buf, format="PNG")

    resp = client.post(
        "/api/posts",
        headers=headers,
        data={
            "title": "Screenshot of Portal Error",
            "description": "Cannot submit course survey.",
            "category": "wifi_it",
            "location": "Student Portal",
        },
        files={"photo": ("error.png", buf.getvalue(), "image/png")},
    )
    assert resp.status_code == 201
    assert resp.json()["attachment"]["width"] == 600
    assert resp.json()["attachment"]["height"] == 400


def test_upload_exceeding_max_upload_mb_returns_413(
    test_settings: Settings,
    test_engine,
    db_session: Session,
) -> None:
    """Payloads larger than MAX_UPLOAD_MB fail with 413 Payload Too Large."""
    small_limit_settings = replace(test_settings, max_upload_mb=1)
    small_app = create_app(app_settings=small_limit_settings, db_engine=test_engine)

    student = create_test_user(db_session, email="big@campus.test")
    headers = {"Authorization": f"Bearer {create_access_token(student, small_limit_settings)}"}
    oversized_bytes = b"x" * (1024 * 1024 + 128)

    with TestClient(small_app) as local_client:
        resp = local_client.post(
            "/api/posts",
            headers=headers,
            data={
                "title": "Too Big",
                "description": "Huge upload",
                "category": "labs",
                "location": "Lab 1",
            },
            files={"photo": ("huge.jpg", oversized_bytes, "image/jpeg")},
        )
    assert resp.status_code == 413


def test_upload_corrupt_or_non_image_rejected(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
) -> None:
    """Fake, empty-named, or corrupt image bytes fail with 400/422."""
    student = create_test_user(db_session, email="badimg@campus.test")
    headers = {"Authorization": f"Bearer {create_access_token(student, test_settings)}"}

    for fname, data in (
        ("fake.jpg", b"<html>not an image</html>"),
        ("empty.png", b""),
        ("truncated.jpg", _build_exif_jpeg_bytes(400, 300)[:120]),
    ):
        resp = client.post(
            "/api/posts",
            headers=headers,
            data={
                "title": "Bad Photo",
                "description": "Corrupt upload test",
                "category": "facilities",
                "location": "Dorm B",
            },
            files={"photo": (fname, data, "image/jpeg")},
        )
        assert resp.status_code in {400, 422}


def test_get_attachment_etag_304_and_nocache(
    client: TestClient,
    db_session: Session,
) -> None:
    """GET /api/attachments/{id} supports ETag -> 304 and ?nocache=1 -> 200 no-store."""
    student = create_test_user(db_session)
    post = create_test_post(db_session, author_id=student.id)

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 200, 30)).save(buf, format="WEBP")
    img_bytes = buf.getvalue()
    att = create_test_attachment(
        db_session,
        post_id=post.id,
        width=64,
        height=64,
        data=img_bytes,
    )

    first = client.get(f"/api/attachments/{att.id}")
    assert first.status_code == 200
    assert first.content == img_bytes
    assert first.headers["content-type"] == "image/webp"
    assert first.headers["content-length"] == str(len(img_bytes))
    etag = first.headers.get("etag")
    assert etag is not None

    cached = client.get(f"/api/attachments/{att.id}", headers={"If-None-Match": etag})
    assert cached.status_code == 304
    assert cached.content == b""

    nocache = client.get(
        f"/api/attachments/{att.id}",
        params={"nocache": "1"},
        headers={"If-None-Match": etag},
    )
    assert nocache.status_code == 200
    assert nocache.content == img_bytes
    assert nocache.headers.get("cache-control") == "no-store"


def test_get_missing_attachment_returns_404(client: TestClient) -> None:
    """Missing attachment ID returns 404."""
    assert client.get("/api/attachments/999999").status_code == 404


def test_multipart_uploads_over_1mb_write_zero_temp_files(
    client: TestClient,
    db_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Uploads >1 MB (both valid and rejected 413) execute strictly in memory with zero temp files."""
    student = create_test_user(db_session, email="memonly@campus.test")
    headers = {"Authorization": f"Bearer {create_access_token(student, test_settings)}"}

    # Build a >1.2 MB incompressible PNG (exceeds Starlette's default 1 MB SpooledTemporaryFile threshold)
    width, height = 750, 600
    noisy_img = Image.frombytes("RGB", (width, height), os.urandom(width * height * 3))
    buf = io.BytesIO()
    noisy_img.save(buf, format="PNG")
    large_png_bytes = buf.getvalue()
    assert len(large_png_bytes) > 1024 * 1024

    def _forbid_tempfile(*_args, **_kwargs):
        raise AssertionError("Temporary file creation is forbidden during uploads")

    monkeypatch.setattr(tempfile, "TemporaryFile", _forbid_tempfile)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", _forbid_tempfile)
    monkeypatch.setattr(tempfile, "SpooledTemporaryFile", _forbid_tempfile)
    monkeypatch.setattr(tempfile, "mkstemp", _forbid_tempfile)
    monkeypatch.setattr(formparsers, "SpooledTemporaryFile", _forbid_tempfile)

    ok_resp = client.post(
        "/api/posts",
        headers=headers,
        data={
            "title": "High-res lab photo",
            "description": "Large PNG uploaded without touching disk.",
            "category": "labs",
            "location": "Lab 12",
        },
        files={"photo": ("large_noisy.png", large_png_bytes, "image/png")},
    )
    assert ok_resp.status_code == 201
    assert ok_resp.json()["attachment"]["width"] == width
    assert ok_resp.json()["attachment"]["height"] == height

    oversized_bytes = b"z" * (test_settings.max_upload_mb * 1024 * 1024 + 512)
    too_big_resp = client.post(
        "/api/posts",
        headers=headers,
        data={
            "title": "Oversized payload",
            "description": "Should reject mid-stream with zero disk writes.",
            "category": "labs",
            "location": "Lab 12",
        },
        files={"photo": ("oversized.jpg", oversized_bytes, "image/jpeg")},
    )
    assert too_big_resp.status_code == 413
