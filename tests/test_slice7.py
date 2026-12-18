from pathlib import Path

from fastapi.testclient import TestClient

from api.app import create_app
from data.gen import generate_all
from pipeline.ingest import load_scenario_jsonl
from pipeline.perception import DeterministicPerceptionProvider
from pipeline.query_agent import QueryAgent
from pipeline.runner import process_ticks
from pipeline.summaries import build_hierarchical_summaries
from storage.db import Database
from storage.index import FrameIndex


def test_hierarchical_summaries_bounded_context_on_long_day(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "long_day.jsonl")

    db = Database(tmp_path / "long_sum.db")
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata")
    counts = build_hierarchical_summaries(db=db, property_tz="Asia/Kolkata")

    assert counts["minute"] > 0
    assert counts["hour"] >= 24
    assert counts["day"] >= 1

    hour_rows = db.fetch_summaries(level="hour")
    day_rows = db.fetch_summaries(level="day")
    assert len(hour_rows) >= 24
    assert len(day_rows) >= 1
    # Compact hour summaries must be tiny compared to 2,120 raw captions
    total_hour_chars = sum(len(r["text"]) for r in hour_rows)
    assert total_hour_chars < 15000


def test_qa_cites_frame_ids_and_matches_structured_counts(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "repeat_vehicle.jsonl")

    db = Database(tmp_path / "qa.db")
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata")
    build_hierarchical_summaries(db=db, property_tz="Asia/Kolkata")

    agent = QueryAgent(db=db, index=FrameIndex(db=db, property_tz="Asia/Kolkata"), property_tz="Asia/Kolkata")

    res_obj = agent.answer("What objects were in the video?")
    assert res_obj["mode"] == "deterministic_fallback"
    assert "truck" in res_obj["answer"].lower()
    assert len(res_obj["cited_frame_ids"]) >= 1
    assert "stats" in res_obj["tools_used"]

    res_visits = agent.answer("How many times did the blue Ford F150 enter?")
    assert "2" in res_visits["answer"]
    assert set(res_visits["cited_frame_ids"]).issuperset({1, 4})


def test_chat_endpoint_fallback_and_rate_limit(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    app = create_app(
        db_path=tmp_path / "chat.db",
        scenarios_dir=scen_dir,
        default_scenario="midnight_loiter",
        llm_rate_limit=3,
    )
    with TestClient(app) as client:
        r = client.post("/chat", json={"question": "Why did alerts fire?"})
        assert r.status_code == 200
        body = r.json()
        assert body["mode"] == "deterministic_fallback"
        assert "LOITER" in body["answer"] or "AFTER_HOURS_PRESENCE" in body["answer"]
        assert len(body["cited_frame_ids"]) >= 1

        sums = client.get("/summaries", params={"level": "day"})
        assert sums.status_code == 200
        assert len(sums.json()["summaries"]) >= 1

        # Verify rate limit applies to /chat
        assert client.post("/chat", json={"question": "What objects?"}).status_code == 200
        assert client.post("/chat", json={"question": "What objects?"}).status_code == 200
        assert client.post("/chat", json={"question": "What objects?"}).status_code == 429
