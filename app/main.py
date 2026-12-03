"""FastAPI application entrypoint, observability middleware, and health probe."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
import socket

from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.auth import get_settings
from app.config import Settings, settings as default_settings
from app.database import create_db_engine, create_session_factory, engine as default_engine, get_db
from app.routes import attachment_routes, auth_routes, official_routes, post_routes
from app.schemas import PublicConfigResponse
from scripts.init_db import init_db

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class ServedByHeaderMiddleware:
    """Pure-ASGI middleware attaching X-Served-By to every HTTP response."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_header(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Served-By"] = socket.gethostname()
            await send(message)

        await self.app(scope, receive, send_with_header)


def create_app(
    app_settings: Settings | None = None,
    db_engine: Engine | None = None,
) -> FastAPI:
    """Create and configure the Flagged FastAPI application."""
    resolved_settings = app_settings or default_settings
    resolved_engine = db_engine or (
        create_db_engine(resolved_settings) if app_settings is not None else default_engine
    )
    owns_engine = db_engine is None and app_settings is not None

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        if resolved_settings.auto_init_db:
            init_db(resolved_engine)
        try:
            yield
        finally:
            if owns_engine:
                resolved_engine.dispose()

    fastapi_app = FastAPI(
        title="Flagged — University Feedback & Issue Board",
        version="0.1.0",
        lifespan=lifespan,
    )
    fastapi_app.state.settings = resolved_settings
    fastapi_app.state.engine = resolved_engine
    fastapi_app.state.session_factory = create_session_factory(resolved_engine)

    fastapi_app.add_middleware(ServedByHeaderMiddleware)

    @fastapi_app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, _exc: Exception) -> PlainTextResponse:
        return PlainTextResponse(
            "Internal Server Error",
            status_code=500,
            headers={"X-Served-By": socket.gethostname()},
        )

    @fastapi_app.get("/health", tags=["observability"])
    def health_check(db: Session = Depends(get_db)):
        host = socket.gethostname()
        try:
            db.execute(text("SELECT 1"))
            return {"status": "ok", "db": "connected", "host": host}
        except Exception:
            return JSONResponse(
                status_code=503,
                content={"status": "error", "db": "disconnected", "host": host},
            )

    @fastapi_app.get("/api/config", response_model=PublicConfigResponse, tags=["config"])
    def get_public_config(
        app_settings: Settings = Depends(get_settings),
    ) -> PublicConfigResponse:
        """Expose non-secret UI flags and upload limits to frontend pages."""
        return PublicConfigResponse(
            show_demo_credentials=app_settings.show_demo_credentials,
            max_upload_mb=app_settings.max_upload_mb,
        )

    def _html_page(filename: str) -> FileResponse:
        return FileResponse(STATIC_DIR / filename, media_type="text/html")

    @fastapi_app.get("/", include_in_schema=False)
    def serve_feed_page() -> FileResponse:
        return _html_page("index.html")

    @fastapi_app.get("/posts/{post_id}", include_in_schema=False)
    def serve_post_detail_page(post_id: int) -> FileResponse:
        _ = post_id
        return _html_page("index.html")

    @fastapi_app.get("/official", include_in_schema=False)
    def serve_official_page() -> FileResponse:
        return _html_page("official.html")

    @fastapi_app.get("/auth", include_in_schema=False)
    def serve_auth_page() -> FileResponse:
        return _html_page("auth.html")

    fastapi_app.include_router(auth_routes.router)
    fastapi_app.include_router(post_routes.router)
    fastapi_app.include_router(attachment_routes.router)
    fastapi_app.include_router(official_routes.router)
    fastapi_app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    return fastapi_app


app = create_app()
