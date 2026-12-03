"""Phase 4 tests: UI HTML page routes, static assets, offline CSS, and /api/config."""

from __future__ import annotations

from dataclasses import replace
import re
import socket

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Engine

from app.config import Settings
from app.main import create_app


@pytest.mark.parametrize("path", ["/", "/posts/123", "/official", "/auth"])
def test_html_page_routes_return_200(client: TestClient, path: str) -> None:
    """All clean UI page routes serve 200 text/html with X-Served-By."""
    resp = client.get(path)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert resp.headers.get("X-Served-By") == socket.gethostname()
    assert 'id="served-by-host"' in resp.text


def test_post_detail_route_serves_same_shell_as_feed(client: TestClient) -> None:
    """Deep-linked /posts/{id} serves index.html so browser reloads preserve detail view."""
    root_resp = client.get("/")
    detail_resp = client.get("/posts/999")
    assert root_resp.status_code == 200
    assert detail_resp.status_code == 200
    assert detail_resp.text == root_resp.text

    invalid_resp = client.get("/posts/not-an-integer")
    assert invalid_resp.status_code == 422


@pytest.mark.parametrize(
    ("asset_path", "expected_mime_fragment"),
    [
        ("/static/fallback.css", "text/css"),
        ("/static/js/api.js", "javascript"),
        ("/static/js/feed.js", "javascript"),
        ("/static/js/official.js", "javascript"),
    ],
)
def test_static_assets_served(
    client: TestClient,
    asset_path: str,
    expected_mime_fragment: str,
) -> None:
    """All required CSS and ES module JS assets return 200 OK with proper MIME types."""
    resp = client.get(asset_path)
    assert resp.status_code == 200
    assert expected_mime_fragment in resp.headers["content-type"].lower()
    assert resp.headers.get("X-Served-By") == socket.gethostname()
    assert len(resp.text.strip()) > 0


@pytest.mark.parametrize(
    ("page_path", "expected_script"),
    [
        ("/", "/static/js/feed.js"),
        ("/posts/123", "/static/js/feed.js"),
        ("/official", "/static/js/official.js"),
        ("/auth", "/static/js/api.js"),
    ],
)
def test_html_references_offline_fallback_and_scripts(
    client: TestClient,
    page_path: str,
    expected_script: str,
) -> None:
    """Every HTML page links fallback.css and its ES modules with zero dead /static links."""
    html = client.get(page_path).text
    assert 'href="/static/fallback.css"' in html
    assert "https://cdn.tailwindcss.com" in html
    assert expected_script in html

    # Verify every /static/... asset referenced by the page actually resolves cleanly.
    referenced_assets = set(re.findall(r"""["'](/static/[^"']+)["']""", html))
    assert "/static/fallback.css" in referenced_assets
    assert expected_script in referenced_assets
    for asset_url in referenced_assets:
        asset_resp = client.get(asset_url)
        assert asset_resp.status_code == 200, f"Dead static reference {asset_url} in {page_path}"


def test_api_config_endpoint(
    client: TestClient,
    test_settings: Settings,
    test_engine: Engine,
) -> None:
    """GET /api/config reflects runtime Settings values and attaches X-Served-By."""
    resp = client.get("/api/config")
    assert resp.status_code == 200
    assert resp.headers.get("X-Served-By") == socket.gethostname()
    assert resp.json() == {
        "show_demo_credentials": test_settings.show_demo_credentials,
        "max_upload_mb": test_settings.max_upload_mb,
    }

    custom_settings = replace(
        test_settings,
        show_demo_credentials=False,
        max_upload_mb=12,
    )
    custom_app = create_app(app_settings=custom_settings, db_engine=test_engine)
    with TestClient(custom_app) as custom_client:
        override_resp = custom_client.get("/api/config")
        assert override_resp.status_code == 200
        assert override_resp.json() == {
            "show_demo_credentials": False,
            "max_upload_mb": 12,
        }
