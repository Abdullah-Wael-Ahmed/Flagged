"""Pure in-memory streaming multipart/form-data parser (zero disk spooling)."""

from __future__ import annotations

import codecs
from dataclasses import dataclass

from fastapi import HTTPException, Request, status
from python_multipart.multipart import FormParserError, MultipartParser, parse_options_header

MAX_TEXT_FIELD_BYTES = 64 * 1024
MAX_MULTIPART_PARTS = 20


@dataclass(frozen=True)
class InMemoryUpload:
    """Uploaded file buffered strictly in memory (never spooled to disk)."""

    filename: str
    content_type: str
    data: bytes


@dataclass(frozen=True)
class ParsedMultipartForm:
    """Text fields and in-memory file parts parsed from multipart/form-data."""

    fields: dict[str, str]
    files: dict[str, InMemoryUpload]


def _resolve_charset(raw_charset: bytes | None) -> str:
    if not raw_charset:
        return "utf-8"
    candidate = raw_charset.decode("latin-1", errors="replace")
    try:
        return codecs.lookup(candidate).name
    except LookupError:
        return "utf-8"


async def parse_multipart_in_memory(
    request: Request,
    *,
    max_upload_mb: int,
) -> ParsedMultipartForm:
    """Stream-parse multipart/form-data strictly in RAM with mid-stream size limits."""
    _, params = parse_options_header(request.headers.get("content-type", ""))
    boundary = params.get(b"boundary")
    if not boundary:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Missing multipart boundary",
        )

    charset = _resolve_charset(params.get(b"charset"))
    max_file_bytes = max_upload_mb * 1024 * 1024

    fields: dict[str, str] = {}
    files: dict[str, InMemoryUpload] = {}

    part_count = 0
    partial_header_name = bytearray()
    partial_header_value = bytearray()
    part_headers: dict[bytes, bytes] = {}
    part_field_name = ""
    part_filename: str | None = None
    part_content_type = "application/octet-stream"
    part_buffer = bytearray()

    def on_part_begin() -> None:
        nonlocal part_count, part_headers, part_field_name, part_filename
        nonlocal part_content_type, part_buffer
        part_count += 1
        if part_count > MAX_MULTIPART_PARTS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Too many multipart form fields",
            )
        partial_header_name.clear()
        partial_header_value.clear()
        part_headers = {}
        part_field_name = ""
        part_filename = None
        part_content_type = "application/octet-stream"
        part_buffer = bytearray()

    def on_header_field(data: bytes, start: int, end: int) -> None:
        partial_header_name.extend(data[start:end])

    def on_header_value(data: bytes, start: int, end: int) -> None:
        partial_header_value.extend(data[start:end])

    def on_header_end() -> None:
        header_name = bytes(partial_header_name).lower()
        part_headers[header_name] = bytes(partial_header_value)
        partial_header_name.clear()
        partial_header_value.clear()

    def on_headers_finished() -> None:
        nonlocal part_field_name, part_filename, part_content_type
        _, options = parse_options_header(part_headers.get(b"content-disposition", b""))
        raw_name = options.get(b"name")
        if raw_name is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Multipart part is missing Content-Disposition name",
            )
        part_field_name = raw_name.decode(charset, errors="replace")
        if b"filename" in options:
            part_filename = options[b"filename"].decode(charset, errors="replace")
            raw_ct = part_headers.get(b"content-type")
            if raw_ct:
                part_content_type = raw_ct.decode("latin-1", errors="replace")

    def on_part_data(data: bytes, start: int, end: int) -> None:
        chunk_len = end - start
        if part_filename is not None:
            if len(part_buffer) + chunk_len > max_file_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Uploaded photo exceeds the {max_upload_mb} MB limit",
                )
        elif len(part_buffer) + chunk_len > MAX_TEXT_FIELD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Form text field exceeds maximum allowed size",
            )
        part_buffer.extend(data[start:end])

    def on_part_end() -> None:
        if part_filename is not None:
            files[part_field_name] = InMemoryUpload(
                filename=part_filename,
                content_type=part_content_type,
                data=bytes(part_buffer),
            )
        else:
            fields[part_field_name] = part_buffer.decode(charset, errors="replace")

    callbacks = {
        "on_part_begin": on_part_begin,
        "on_header_field": on_header_field,
        "on_header_value": on_header_value,
        "on_header_end": on_header_end,
        "on_headers_finished": on_headers_finished,
        "on_part_data": on_part_data,
        "on_part_end": on_part_end,
    }

    try:
        parser = MultipartParser(boundary, callbacks)
        async for chunk in request.stream():
            if chunk:
                parser.write(chunk)
        parser.finalize()
    except HTTPException:
        raise
    except FormParserError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid multipart/form-data payload",
        ) from exc

    return ParsedMultipartForm(fields=fields, files=files)
