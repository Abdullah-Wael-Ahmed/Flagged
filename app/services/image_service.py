"""Pure in-memory Pillow image validation, EXIF stripping, resizing, and re-encoding."""

from __future__ import annotations

from dataclasses import dataclass
import io
from pathlib import Path

from fastapi import HTTPException, status
from PIL import Image, ImageOps, UnidentifiedImageError, features

from app.config import settings as default_settings

ALLOWED_IMAGE_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})
MAX_IMAGE_EDGE_PX = 1200
WEBP_QUALITY = 82
JPEG_QUALITY = 85


@dataclass(frozen=True)
class ProcessedImage:
    """Processed image payload ready for PostgreSQL BYTEA storage."""

    filename: str
    mime_type: str
    size_bytes: int
    width: int
    height: int
    data: bytes


def _sanitize_filename(original_filename: str | None, extension: str) -> str:
    raw_name = Path(original_filename or "upload").name
    stem = Path(raw_name).stem.strip() or "upload"
    max_stem_len = 160 - len(extension)
    safe_stem = "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in stem)
    safe_stem = safe_stem[:max_stem_len].strip("._") or "upload"
    return f"{safe_stem}{extension}"


def _to_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def process_image_bytes(
    raw_bytes: bytes,
    *,
    filename: str | None = None,
    max_upload_mb: int | None = None,
) -> ProcessedImage:
    """Validate, EXIF-strip, resize (<=1200px), and re-encode an image in memory."""
    resolved_limit_mb = (
        max_upload_mb if max_upload_mb is not None else default_settings.max_upload_mb
    )
    max_bytes = resolved_limit_mb * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Uploaded photo exceeds the {resolved_limit_mb} MB limit",
        )
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Uploaded photo file is empty",
        )

    try:
        with Image.open(io.BytesIO(raw_bytes)) as opened:
            if opened.format not in ALLOWED_IMAGE_FORMATS:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Unsupported image format. Allowed formats: JPEG, PNG, WebP",
                )
            opened.load()
            transposed = ImageOps.exif_transpose(opened)
            rgb_image = _to_rgb(transposed)
    except HTTPException:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid or corrupted image file",
        ) from exc

    if max(rgb_image.size) > MAX_IMAGE_EDGE_PX:
        rgb_image.thumbnail((MAX_IMAGE_EDGE_PX, MAX_IMAGE_EDGE_PX), Image.Resampling.LANCZOS)

    width, height = rgb_image.size
    output = io.BytesIO()
    if features.check("webp"):
        rgb_image.save(output, format="WEBP", quality=WEBP_QUALITY, method=4)
        mime_type = "image/webp"
        extension = ".webp"
    else:
        rgb_image.save(output, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        mime_type = "image/jpeg"
        extension = ".jpg"

    encoded_bytes = output.getvalue()
    return ProcessedImage(
        filename=_sanitize_filename(filename, extension),
        mime_type=mime_type,
        size_bytes=len(encoded_bytes),
        width=width,
        height=height,
        data=encoded_bytes,
    )
