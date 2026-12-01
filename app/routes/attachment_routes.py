"""Public binary photo attachment streaming endpoint with ETag and ?nocache=1 support."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Attachment

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


def _etag_matches(header_value: str | None, expected_etag: str) -> bool:
    if not header_value:
        return False
    for raw_candidate in header_value.split(","):
        candidate = raw_candidate.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:].strip()
        if candidate == expected_etag:
            return True
    return False


@router.get("/{attachment_id}")
def get_attachment(
    attachment_id: int,
    request: Request,
    nocache: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Stream resized photo bytes from PostgreSQL BYTEA."""
    attachment = db.get(Attachment, attachment_id)
    if attachment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")

    if nocache:
        headers = {
            "Content-Length": str(attachment.size_bytes),
            "Cache-Control": "no-store",
        }
    else:
        etag = f'"att-{attachment.id}-{attachment.size_bytes}"'
        cache_headers = {
            "ETag": etag,
            "Cache-Control": "public, max-age=86400",
        }
        if _etag_matches(request.headers.get("if-none-match"), etag):
            return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=cache_headers)
        headers = {
            "Content-Length": str(attachment.size_bytes),
            **cache_headers,
        }

    return Response(
        content=attachment.data,
        media_type=attachment.mime_type,
        headers=headers,
    )
