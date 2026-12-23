"""Tests for serving the production frontend build with SPA fallback."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


def _build_dist(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text(
        "<!doctype html><html><body><div id=\"root\"></div></body></html>",
        encoding="utf-8",
    )
    (assets / "index-abc123.js").write_text("console.log('app');", encoding="utf-8")
    (dist / "manifest.webmanifest").write_text("{}", encoding="utf-8")
    return dist


def test_frontend_dist_is_served_with_spa_fallback_and_safe_headers(tmp_path: Path):
    dist = _build_dist(tmp_path)
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'frontend_test.db'}",
        extractor_mode="mock",
    )
    app = create_app(settings, frontend_dist=dist)

    with TestClient(app) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert "id=\"root\"" in root.text
        assert root.headers["cache-control"] == "no-cache"

        asset = client.get("/assets/index-abc123.js")
        assert asset.status_code == 200
        assert "console.log('app')" in asset.text
        assert "immutable" in asset.headers["cache-control"]

        manifest = client.get("/manifest.webmanifest")
        assert manifest.status_code == 200
        assert manifest.json() == {}

        # Client-side routes fall back to index.html for the SPA router.
        spa_route = client.get("/groups/group-123")
        assert spa_route.status_code == 200
        assert "id=\"root\"" in spa_route.text

        # Missing static files do not accidentally return index.html.
        assert client.get("/assets/missing.js").status_code == 404

        # Unknown API routes remain JSON 404s instead of being swallowed by SPA.
        api_missing = client.get("/api/does-not-exist")
        assert api_missing.status_code == 404
        assert api_missing.json() == {"detail": "not found"}

        # Path traversal attempts never escape the frontend build directory.
        traversal = client.get("/%2e%2e/%2e%2e/README.md")
        assert traversal.status_code == 404


def test_missing_frontend_build_returns_clean_404(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'no_frontend.db'}",
        extractor_mode="mock",
    )
    app = create_app(settings, frontend_dist=tmp_path / "missing-dist")

    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 404
        assert response.json() == {"detail": "frontend build not found"}
        # API routes are unaffected.
        assert client.get("/api/health").status_code == 200
