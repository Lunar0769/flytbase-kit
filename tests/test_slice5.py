from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from data.gen import generate_all


def test_root_serves_dashboard_html(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    app = create_app(db_path=tmp_path / "ui.db", scenarios_dir=scen_dir, default_scenario="normal_day")
    with TestClient(app) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        html = resp.text
        assert "Drone Security Analyst" in html
        assert "property-map" in html
        assert "inject-form" in html
        assert "scenario-select" in html


def test_injected_frame_uses_zone_coordinates_and_summary(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    app = create_app(db_path=tmp_path / "coords.db", scenarios_dir=scen_dir, default_scenario="midnight_loiter")
    with TestClient(app) as client:
        inj = client.post(
            "/frames/inject",
            json={
                "ts": "2026-12-19T00:10:00+05:30",
                "zone": "garage",
                "frame_text": "Red pickup truck entering garage.",
            },
        )
        assert inj.status_code == 200
        tel = inj.json()["frame"]["telemetry"]
        assert 65.0 <= tel["x"] <= 92.0
        assert 10.0 <= tel["y"] <= 35.0

        summary = client.get("/summary")
        assert summary.status_code == 200
        data = summary.json()
        assert data["mode"] == "deterministic_fallback"
        assert "midnight_loiter" in data["summary"] or "frame" in data["summary"].lower()
        assert data["stats"]["frames"] == 7


def test_dockerfile_and_dockerignore_valid() -> None:
    root = Path(__file__).resolve().parent.parent
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "python:3.11-slim" in dockerfile
    assert "uvicorn api.app:app" in dockerfile
    assert "/healthz" in dockerfile or "PORT" in dockerfile

    dockerignore = (root / ".dockerignore").read_text(encoding="utf-8")
    assert ".env" in dockerignore
    assert ".venv" in dockerignore
