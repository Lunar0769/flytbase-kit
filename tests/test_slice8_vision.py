import base64
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from data.gen import generate_all

TINY_JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9").decode("ascii")


def test_inject_image_fallback_without_key(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    app = create_app(db_path=tmp_path / "vis_fb.db", scenarios_dir=scen_dir, default_scenario="normal_day")
    with TestClient(app) as client:
        res = client.post(
            "/frames/inject-image",
            json={
                "ts": "2026-12-19T00:10:00+05:30",
                "zone": "main_gate",
                "image_b64": TINY_JPEG_B64,
                "mime_type": "image/jpeg",
                "hint_text": "White pickup truck idling near main gate.",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["provider_mode"] == "deterministic_fallback"
        assert body["frame"]["detections"][0]["canonical_type"] == "truck"
        assert len(body["alerts"]) >= 1


def test_inject_image_with_mocked_gemini_vision(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key-for-mock")
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    mock_gemini_resp = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "caption": "Black Toyota Hilux pickup stopped by main gate at night.",
                                    "detections": [
                                        {
                                            "canonical_type": "truck",
                                            "raw_label": "pickup",
                                            "attrs": {"color": "black", "make": "Toyota", "model": "Hilux"},
                                            "activity": "parked",
                                            "zone_mentioned": "main_gate",
                                            "hazard_flags": [],
                                            "confidence": 0.94,
                                        }
                                    ],
                                }
                            )
                        }
                    ]
                }
            }
        ]
    }

    class _FakeResp:
        def __init__(self, payload: bytes) -> None:
            self._buf = io.BytesIO(payload)

        def read(self) -> bytes:
            return self._buf.read()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda req, timeout=10.0: _FakeResp(json.dumps(mock_gemini_resp).encode("utf-8")),
    )

    app = create_app(db_path=tmp_path / "vis_live.db", scenarios_dir=scen_dir, default_scenario="normal_day")
    with TestClient(app) as client:
        res = client.post(
            "/frames/inject-image",
            json={
                "ts": "2026-12-19T00:12:00+05:30",
                "zone": "main_gate",
                "image_b64": TINY_JPEG_B64,
                "mime_type": "image/jpeg",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["provider_mode"] == "gemini"
        assert "Black Toyota Hilux" in body["frame"]["caption"]
        assert body["frame"]["detections"][0]["canonical_type"] == "truck"
        assert any(a["rule_id"] == "UNKNOWN_VEHICLE_NIGHT" for a in body["alerts"])


def test_inject_image_rejects_bad_mime_and_oversized(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    app = create_app(db_path=tmp_path / "vis_val.db", scenarios_dir=scen_dir, default_scenario="normal_day")
    with TestClient(app) as client:
        bad_mime = client.post(
            "/frames/inject-image",
            json={
                "ts": "2026-12-19T00:12:00+05:30",
                "zone": "main_gate",
                "image_b64": TINY_JPEG_B64,
                "mime_type": "application/pdf",
            },
        )
        assert bad_mime.status_code == 422

        too_big = client.post(
            "/frames/inject-image",
            json={
                "ts": "2026-12-19T00:12:00+05:30",
                "zone": "main_gate",
                "image_b64": "A" * 2_600_000,
                "mime_type": "image/jpeg",
            },
        )
        assert too_big.status_code == 422


def test_reset_endpoint_clears_memory_for_vod_testing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    app = create_app(db_path=tmp_path / "reset.db", scenarios_dir=scen_dir, default_scenario="midnight_loiter")
    with TestClient(app) as client:
        assert client.get("/healthz").json()["frames_count"] == 6
        r = client.post("/reset")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "reset"
        assert body["stats"]["frames"] == 0
        assert body["stats"]["entities"] == 0
        assert body["stats"]["open_alerts"] == 0
        assert client.get("/healthz").json()["frames_count"] == 0
