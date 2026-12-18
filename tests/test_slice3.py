from pathlib import Path

from data.gen import generate_all
from pipeline.ingest import load_scenario_jsonl
from pipeline.memory import EntityMemory
from pipeline.models import FrameTick, Telemetry
from pipeline.perception import DeterministicPerceptionProvider
from pipeline.rules import RulesEngine, load_property_config
from pipeline.runner import process_ticks
from storage.db import Database


def test_alert_raised_at_midnight(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "midnight_loiter.jsonl")

    db = Database(tmp_path / "midnight.db")
    rules = RulesEngine(db=db, property_cfg=load_property_config())
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata", rules=rules)

    alerts = db.fetch_alerts()
    loiter = [a for a in alerts if a["rule_id"] == "LOITER"]
    assert len(loiter) == 1
    alert = loiter[0]
    assert alert["zone"] == "main_gate"
    assert alert["severity"] in {"HIGH", "CRITICAL"}
    assert alert["status"] == "closed"  # Frame 6 reports person departed
    assert len(alert["evidence_frame_ids"]) >= 2
    assert alert["recommended_action"]
    assert alert["explanation"]
    assert alert["why_not_higher"] is not None


def test_same_behaviour_noon_not_high_severity(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "noon_loiter_benign.jsonl")

    db = Database(tmp_path / "noon.db")
    rules = RulesEngine(db=db, property_cfg=load_property_config())
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata", rules=rules)

    alerts = db.fetch_alerts()
    high_or_crit = [a for a in alerts if a["severity"] in {"HIGH", "CRITICAL"}]
    assert high_or_crit == []
    loiter = [a for a in alerts if a["rule_id"] == "LOITER"]
    assert len(loiter) <= 1
    if loiter:
        assert loiter[0]["severity"] in {"INFO", "LOW"}
        assert "business hours" in loiter[0]["why_not_higher"].lower() or "uniform" in loiter[0]["why_not_higher"].lower()


def test_no_alert_spam_on_dwell_and_escalates_streaming(tmp_path: Path) -> None:
    db = Database(tmp_path / "spam.db")
    rules = RulesEngine(db=db, property_cfg=load_property_config())
    memory = EntityMemory(db=db, property_tz="Asia/Kolkata")
    provider = DeterministicPerceptionProvider()

    ticks = [
        FrameTick(
            frame_id=i + 1,
            ts=f"2026-12-19T00:{i:02d}:00+05:30",
            telemetry=Telemetry(zone="main_gate", x=14.0, y=12.0, alt_m=30.0, battery_pct=85, gps_ok=True, docked=False),
            frame_text="Person in dark hoodie loitering at main gate.",
        )
        for i in range(6)
    ]

    # Stream tick-by-tick to verify threshold frame & dedupe
    process_ticks([ticks[0]], db=db, perception=provider, property_tz="Asia/Kolkata", memory=memory, rules=rules)
    assert [a for a in db.fetch_alerts() if a["rule_id"] == "LOITER"] == []

    process_ticks([ticks[1]], db=db, perception=provider, property_tz="Asia/Kolkata", memory=memory, rules=rules)
    loiter_after_2 = [a for a in db.fetch_alerts() if a["rule_id"] == "LOITER"]
    assert len(loiter_after_2) == 1
    first_sev = loiter_after_2[0]["severity"]

    process_ticks(ticks[2:], db=db, perception=provider, property_tz="Asia/Kolkata", memory=memory, rules=rules)
    loiter_after_6 = [a for a in db.fetch_alerts() if a["rule_id"] == "LOITER"]
    assert len(loiter_after_6) == 1
    assert loiter_after_6[0]["status"] == "open"
    assert loiter_after_6[0]["evidence_frame_ids"] == [1, 2, 3, 4, 5, 6]
    assert loiter_after_6[0]["severity"] in {"HIGH", "CRITICAL"}
    assert first_sev in {"HIGH", "CRITICAL"}


def test_sensor_conflict_flagged_and_lowers_trust(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "sensor_conflict.jsonl")

    db = Database(tmp_path / "conflict.db")
    rules = RulesEngine(db=db, property_cfg=load_property_config())
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata", rules=rules)

    conflicts = [a for a in db.fetch_alerts() if a["rule_id"] == "SENSOR_CONFLICT"]
    assert len(conflicts) >= 1
    assert conflicts[0]["severity"] in {"MEDIUM", "HIGH"}
    conflict_fid = conflicts[0]["evidence_frame_ids"][0]
    dets = db.fetch_detections(frame_id=conflict_fid)
    assert all(d["confidence"] <= 0.5 for d in dets)


def test_emergency_critical_immediate(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "emergency.jsonl")

    db = Database(tmp_path / "emergency.db")
    rules = RulesEngine(db=db, property_cfg=load_property_config())
    provider = DeterministicPerceptionProvider()
    memory = EntityMemory(db=db, property_tz="Asia/Kolkata")

    # Feed only the first emergency frame to confirm latency == 0 frames after arrival
    process_ticks([ticks[0]], db=db, perception=provider, property_tz="Asia/Kolkata", memory=memory, rules=rules)
    hazards = [a for a in db.fetch_alerts() if a["rule_id"] == "HAZARD"]
    assert len(hazards) == 1
    assert hazards[0]["severity"] == "CRITICAL"

    process_ticks(ticks[1:], db=db, perception=provider, property_tz="Asia/Kolkata", memory=memory, rules=rules)
    all_hazards = [a for a in db.fetch_alerts() if a["rule_id"] == "HAZARD"]
    assert len(all_hazards) >= 3
    assert all(h["severity"] == "CRITICAL" for h in all_hazards)


def test_telemetry_faults_and_long_day_generated(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)

    fault_ticks = load_scenario_jsonl(scen_dir / "telemetry_faults.jsonl")
    db = Database(tmp_path / "faults.db")
    rules = RulesEngine(db=db, property_cfg=load_property_config())
    process_ticks(fault_ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata", rules=rules)
    rule_ids = {a["rule_id"] for a in db.fetch_alerts()}
    assert {"BATTERY_LOW", "GPS_LOSS", "ALTITUDE_BREACH", "TELEMETRY_GAP"}.issubset(rule_ids)

    long_ticks = load_scenario_jsonl(scen_dir / "long_day.jsonl")
    assert len(long_ticks) >= 2000
