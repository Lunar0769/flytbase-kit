import json
from datetime import datetime, timezone
from pathlib import Path

from data.gen import generate_all
from pipeline.ingest import TimeOrderBuffer, load_scenario_jsonl
from pipeline.models import FrameTick, Telemetry
from pipeline.perception import DeterministicPerceptionProvider, GeminiPerceptionProvider
from pipeline.runner import process_ticks
from pipeline.time_utils import format_hhmm, is_business_hours, parse_frame_ts
from storage.db import Database


def test_truck_logged_correctly(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    tick = FrameTick(
        frame_id=1,
        ts="2026-12-18T12:00:00+05:30",
        telemetry=Telemetry(zone="garage", x=42.0, y=18.0, alt_m=25.0, battery_pct=88, gps_ok=True, docked=False),
        frame_text="A blue Ford F150 is parked near the garage.",
    )
    provider = DeterministicPerceptionProvider()
    process_ticks([tick], db=db, perception=provider, property_tz="Asia/Kolkata")

    detections = db.fetch_detections(frame_id=1)
    assert len(detections) == 1
    det = detections[0]
    assert det["canonical_type"] == "truck"
    assert det["attrs"]["color"] == "blue"
    assert det["attrs"]["make"] == "Ford"
    assert det["attrs"]["model"] == "F150"
    assert det["zone"] == "garage"

    events = db.fetch_events()
    assert len(events) == 1
    assert "Blue Ford F150" in events[0]["text"]
    assert "garage" in events[0]["text"]
    assert "12:00" in events[0]["text"]


def test_messy_synonyms_normalized(tmp_path: Path) -> None:
    db = Database(tmp_path / "messy.db")
    ticks = [
        FrameTick(
            frame_id=10,
            ts="2026-12-18T14:05:00+05:30",
            telemetry=Telemetry(zone="main_gate", x=10.0, y=4.0, alt_m=30.0, battery_pct=80, gps_ok=True, docked=False),
            frame_text="Reddish pickup F-150 idling by main gate; person in delivery uniform nearby.",
        ),
        FrameTick(
            frame_id=11,
            ts="2026-12-18T14:06:00+05:30",
            telemetry=None,
            frame_text="   ",
        ),
        FrameTick(
            frame_id=12,
            ts="2026-12-18T14:07:00+05:30",
            telemetry=Telemetry(zone="loading_dock", x=55.0, y=22.0, alt_m=32.0, battery_pct=78, gps_ok=True, docked=False),
            frame_text="White lorry reversing into loading dock.",
        ),
    ]
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata")

    d10 = db.fetch_detections(frame_id=10)
    assert {d["canonical_type"] for d in d10} == {"truck", "person"}
    truck_det = next(d for d in d10 if d["canonical_type"] == "truck")
    assert truck_det["attrs"]["model"] == "F150"
    person_det = next(d for d in d10 if d["canonical_type"] == "person")
    assert person_det["attrs"].get("clothing") == "delivery uniform"

    assert db.fetch_detections(frame_id=11) == []
    d12 = db.fetch_detections(frame_id=12)
    assert len(d12) == 1
    assert d12[0]["canonical_type"] == "truck"
    assert d12[0]["attrs"]["color"] == "white"


def test_midnight_boundary_and_timezone() -> None:
    dt_before = parse_frame_ts("2026-12-18T23:59:59+05:30", "Asia/Kolkata")
    dt_after = parse_frame_ts("2026-12-19T00:00:00+05:30", "Asia/Kolkata")
    dt_utc_midnight_ist = parse_frame_ts("2026-12-18T18:30:00+00:00", "Asia/Kolkata")

    assert format_hhmm(dt_before) == "23:59"
    assert format_hhmm(dt_after) == "00:00"
    assert format_hhmm(dt_utc_midnight_ist) == "00:00"
    assert dt_after.date().isoformat() == "2026-12-19"
    assert dt_utc_midnight_ist.date().isoformat() == "2026-12-19"
    assert (dt_after - dt_before).total_seconds() == 1.0

    assert is_business_hours(dt_before, start_hour=8, end_hour=19) is False
    assert is_business_hours(dt_after, start_hour=8, end_hour=19) is False
    dt_noon = parse_frame_ts("2026-12-19T12:00:00+05:30", "Asia/Kolkata")
    assert is_business_hours(dt_noon, start_hour=8, end_hour=19) is True


def test_out_of_order_frames_and_duplicates(tmp_path: Path) -> None:
    raw_ticks = [
        FrameTick(
            frame_id=3,
            ts="2026-12-19T00:00:05+05:30",
            telemetry=Telemetry(zone="main_gate", x=10.0, y=4.0, alt_m=30.0, battery_pct=70, gps_ok=True, docked=False),
            frame_text="Person still standing at main gate.",
        ),
        FrameTick(
            frame_id=1,
            ts="2026-12-18T23:59:58+05:30",
            telemetry=Telemetry(zone="main_gate", x=10.0, y=4.0, alt_m=30.0, battery_pct=71, gps_ok=True, docked=False),
            frame_text="Person walking toward main gate.",
        ),
        FrameTick(
            frame_id=1,
            ts="2026-12-18T23:59:58+05:30",
            telemetry=Telemetry(zone="main_gate", x=10.0, y=4.0, alt_m=30.0, battery_pct=71, gps_ok=True, docked=False),
            frame_text="Person walking toward main gate.",
        ),
        FrameTick(
            frame_id=2,
            ts="2026-12-19T00:00:00+05:30",
            telemetry=Telemetry(zone="main_gate", x=10.0, y=4.0, alt_m=30.0, battery_pct=70, gps_ok=True, docked=False),
            frame_text="Person stops at main gate.",
        ),
    ]
    buf = TimeOrderBuffer(property_tz="Asia/Kolkata")
    ordered = buf.sort_and_dedupe(raw_ticks)
    assert [t.frame_id for t in ordered] == [1, 2, 3]

    db = Database(tmp_path / "ooo.db")
    process_ticks(raw_ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata")
    frames = db.fetch_frames()
    assert [f["frame_id"] for f in frames] == [1, 2, 3]


def test_scenarios_generated_deterministically(tmp_path: Path) -> None:
    out_a = tmp_path / "run_a"
    out_b = tmp_path / "run_b"
    generate_all(out_a)
    generate_all(out_b)

    expected = ["normal_day", "midnight_loiter", "noon_loiter_benign", "messy_inputs"]
    for name in expected:
        jsonl_a = (out_a / f"{name}.jsonl").read_bytes()
        jsonl_b = (out_b / f"{name}.jsonl").read_bytes()
        truth_a = (out_a / f"{name}.truth.json").read_bytes()
        truth_b = (out_b / f"{name}.truth.json").read_bytes()
        assert jsonl_a == jsonl_b
        assert truth_a == truth_b
        ticks = load_scenario_jsonl(out_a / f"{name}.jsonl")
        assert len(ticks) > 0
        truth = json.loads(truth_a.decode("utf-8"))
        assert "expected_entities" in truth
        assert "queries" in truth
    assert (out_a / "README.md").exists()


def test_gemini_perception_falls_back_without_key() -> None:
    provider = GeminiPerceptionProvider(api_key="")
    tick = FrameTick(
        frame_id=99,
        ts="2026-12-18T12:00:00+05:30",
        telemetry=Telemetry(zone="garage", x=42.0, y=18.0, alt_m=25.0, battery_pct=90, gps_ok=True, docked=False),
        frame_text="Blue Ford F150 spotted near garage.",
    )
    result = provider.extract(tick)
    assert result.provider_mode == "deterministic_fallback"
    assert len(result.detections) == 1
    assert result.detections[0].canonical_type == "truck"
