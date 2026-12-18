from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from data.gen import generate_all
from pipeline.ingest import load_scenario_jsonl
from pipeline.perception import DeterministicPerceptionProvider
from pipeline.runner import process_ticks
from storage.db import Database
from storage.index import FrameIndex


def test_query_all_truck_events(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "messy_inputs.jsonl")

    db = Database(tmp_path / "idx.db")
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata")

    idx = FrameIndex(db=db, property_tz="Asia/Kolkata")
    hits = idx.search("show all truck events", k=10)
    hit_ids = sorted(h["frame_id"] for h in hits)
    # messy_inputs has truck events in frames 1 (pickup F-150), 2 (white lorry), 4 (blue truck)
    assert hit_ids == [1, 2, 4]

    by_obj = idx.by_object(canonical_type="truck")
    assert sorted(r["frame_id"] for r in by_obj) == [1, 2, 4]


def test_by_time_midnight_window_and_timeline(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "midnight_loiter.jsonl")

    db = Database(tmp_path / "time_idx.db")
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata")

    idx = FrameIndex(db=db, property_tz="Asia/Kolkata")
    midnight_hits = idx.by_time(
        start="2026-12-19T00:00:00+05:30",
        end="2026-12-19T01:00:00+05:30",
        zone="main_gate",
    )
    assert [h["frame_id"] for h in midnight_hits] == [3, 4, 5, 6]

    people = db.fetch_entities(canonical_type="person")
    assert len(people) == 1
    tl = idx.timeline(people[0]["entity_id"])
    assert len(tl["sightings"]) == 4
    assert len(tl["visits"]) == 1


def test_api_works_without_api_key_and_autoseeds(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    app = create_app(db_path=tmp_path / "api.db", scenarios_dir=scen_dir, default_scenario="normal_day")
    with TestClient(app) as client:
        health = client.get("/healthz")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["llm_mode"] == "deterministic_fallback"
        assert body["frames_count"] == 6

        q = client.get("/query", params={"q": "show all truck events"})
        assert q.status_code == 200
        assert 5 in q.json()["frame_ids"]

        inj = client.post(
            "/frames/inject",
            json={
                "ts": "2026-12-19T00:15:00+05:30",
                "zone": "main_gate",
                "frame_text": "White pickup truck idling near main gate.",
                "alt_m": 30.0,
                "battery_pct": 82,
                "gps_ok": True,
                "docked": False,
            },
        )
        assert inj.status_code == 200
        assert inj.json()["provider_mode"] == "deterministic_fallback"
        assert len(inj.json()["alerts"]) >= 1


def test_rate_limit_and_size_cap(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    app = create_app(
        db_path=tmp_path / "limit.db",
        scenarios_dir=scen_dir,
        default_scenario="normal_day",
        llm_rate_limit=2,
    )
    with TestClient(app) as client:
        too_long = client.post(
            "/frames/inject",
            json={
                "ts": "2026-12-19T00:20:00+05:30",
                "zone": "main_gate",
                "frame_text": "x" * 600,
            },
        )
        assert too_long.status_code == 422 or too_long.status_code == 400

        r1 = client.post("/frames/inject", json={"ts": "2026-12-19T00:21:00+05:30", "zone": "main_gate", "frame_text": "Clear."})
        r2 = client.post("/frames/inject", json={"ts": "2026-12-19T00:22:00+05:30", "zone": "main_gate", "frame_text": "Clear."})
        r3 = client.post("/frames/inject", json={"ts": "2026-12-19T00:23:00+05:30", "zone": "main_gate", "frame_text": "Clear."})
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r3.status_code == 429
