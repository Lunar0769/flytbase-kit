from pathlib import Path

from data.gen import DEFAULT_SCENARIOS_DIR, generate_all
from pipeline.ingest import load_scenario_jsonl
from pipeline.memory import EntityMemory, MemoryConfig
from pipeline.models import FrameTick, Telemetry
from pipeline.perception import DeterministicPerceptionProvider
from pipeline.runner import process_ticks
from storage.db import Database


def test_repeat_vehicle_counts_two_visits(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "repeat_vehicle.jsonl")

    db = Database(tmp_path / "repeat.db")
    memory = EntityMemory(db=db, property_tz="Asia/Kolkata", config=MemoryConfig(visit_gap_s=900))
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata", memory=memory)

    trucks = db.fetch_entities(canonical_type="truck")
    assert len(trucks) == 1
    f150 = trucks[0]
    assert f150["attrs"]["color"] == "blue"
    assert f150["attrs"]["make"] == "Ford"
    assert f150["attrs"]["model"] == "F150"
    assert f150["visits_today"] == 2
    assert memory.visits_today(f150["entity_id"], ref_ts="2026-12-18T15:00:00+05:30") == 2

    visits = db.fetch_visits(entity_id=f150["entity_id"])
    assert len(visits) == 2
    assert visits[0]["exit_ts"] is not None
    assert "main_gate" in visits[0]["zones"]

    events = db.fetch_events()
    assert any("visit #2" in e["text"].lower() or "entered twice" in e["text"].lower() for e in events)


def test_lookalikes_not_merged(tmp_path: Path) -> None:
    scen_dir = tmp_path / "scenarios"
    generate_all(scen_dir)
    ticks = load_scenario_jsonl(scen_dir / "lookalikes.jsonl")

    db = Database(tmp_path / "lookalikes.db")
    memory = EntityMemory(db=db, property_tz="Asia/Kolkata")
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata", memory=memory)

    trucks = db.fetch_entities(canonical_type="truck")
    models = {t["attrs"].get("model") for t in trucks}
    assert len(trucks) == 2
    assert models == {"F150", "Ranger"}

    vans = db.fetch_entities(canonical_type="van")
    assert len(vans) == 2
    plates = {v["attrs"].get("plate") for v in vans}
    assert len(plates) == 2


def test_ambiguous_match_sets_maybe_same_as_without_merging(tmp_path: Path) -> None:
    db = Database(tmp_path / "ambig.db")
    memory = EntityMemory(
        db=db,
        property_tz="Asia/Kolkata",
        config=MemoryConfig(merge_threshold=0.75, split_threshold=0.35, visit_gap_s=900),
    )
    ticks = [
        FrameTick(
            frame_id=1,
            ts="2026-12-18T10:00:00+05:30",
            telemetry=Telemetry(zone="main_gate", x=12.0, y=10.0, alt_m=30.0, battery_pct=90, gps_ok=True, docked=False),
            frame_text="Blue Ford F150 entering main gate.",
        ),
        FrameTick(
            frame_id=2,
            ts="2026-12-18T10:20:00+05:30",
            telemetry=Telemetry(zone="north_fence", x=28.0, y=82.0, alt_m=30.0, battery_pct=88, gps_ok=True, docked=False),
            frame_text="Blue pickup idling near north fence.",
        ),
    ]
    process_ticks(ticks, db=db, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata", memory=memory)

    trucks = db.fetch_entities(canonical_type="truck")
    assert len(trucks) == 2
    assert trucks[1]["maybe_same_as"] == trucks[0]["entity_id"]


def test_memory_survives_restart_and_tracks_dwell(tmp_path: Path) -> None:
    db_path = tmp_path / "restart.db"
    db1 = Database(db_path)
    mem1 = EntityMemory(db=db1, property_tz="Asia/Kolkata", config=MemoryConfig(visit_gap_s=900))
    first_batch = [
        FrameTick(
            frame_id=1,
            ts="2026-12-18T23:59:50+05:30",
            telemetry=Telemetry(zone="main_gate", x=14.0, y=12.0, alt_m=30.0, battery_pct=80, gps_ok=True, docked=False),
            frame_text="Person in dark hoodie standing at main gate.",
        ),
        FrameTick(
            frame_id=2,
            ts="2026-12-19T00:00:50+05:30",
            telemetry=Telemetry(zone="main_gate", x=14.0, y=12.0, alt_m=30.0, battery_pct=79, gps_ok=True, docked=False),
            frame_text="Person in dark hoodie loitering at main gate.",
        ),
    ]
    process_ticks(first_batch, db=db1, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata", memory=mem1)

    # Simulate process restart with new Database and EntityMemory instances
    db2 = Database(db_path)
    mem2 = EntityMemory(db=db2, property_tz="Asia/Kolkata", config=MemoryConfig(visit_gap_s=900))
    second_batch = [
        FrameTick(
            frame_id=3,
            ts="2026-12-19T00:02:20+05:30",
            telemetry=Telemetry(zone="main_gate", x=14.0, y=12.0, alt_m=30.0, battery_pct=78, gps_ok=True, docked=False),
            frame_text="Person in dark hoodie still standing at main gate.",
        ),
    ]
    process_ticks(second_batch, db=db2, perception=DeterministicPerceptionProvider(), property_tz="Asia/Kolkata", memory=mem2)

    people = db2.fetch_entities(canonical_type="person")
    assert len(people) == 1
    eid = people[0]["entity_id"]
    assert mem2.dwell_seconds(eid, "main_gate") == 150.0
    assert mem2.last_zone(eid) == "main_gate"
    assert len(db2.fetch_visits(entity_id=eid)) == 1
