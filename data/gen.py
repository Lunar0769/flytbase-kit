from __future__ import annotations

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

DEFAULT_SCENARIOS_DIR = Path(__file__).resolve().parent / "scenarios"


def _tick(
    frame_id: int,
    ts: str,
    zone: str,
    x: float,
    y: float,
    frame_text: str,
    *,
    alt_m: float = 32.0,
    battery_pct: int = 86,
    gps_ok: bool = True,
    docked: bool = False,
    omit_telemetry: bool = False,
) -> dict[str, Any]:
    telemetry = None if omit_telemetry else {
        "zone": zone,
        "x": x,
        "y": y,
        "alt_m": alt_m,
        "battery_pct": battery_pct,
        "gps_ok": gps_ok,
        "docked": docked,
    }
    return {
        "frame_id": frame_id,
        "ts": ts,
        "telemetry": telemetry,
        "frame_text": frame_text,
    }


def _build_normal_day(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ticks = [
        _tick(1, "2026-12-18T08:15:00+05:30", "dock", 50.0, 50.0, "Drone docked on charging pad; compound quiet.", alt_m=0.0, battery_pct=100, docked=True),
        _tick(2, "2026-12-18T09:05:00+05:30", "main_gate", 15.0, 12.0, "Silver Honda Civic entering through main gate."),
        _tick(3, "2026-12-18T09:06:00+05:30", "garage", 78.0, 20.0, "Silver Honda Civic parked at garage."),
        _tick(4, "2026-12-18T11:30:00+05:30", "loading_dock", 72.0, 74.0, "White Mercedes Sprinter van reversing at loading dock; person in delivery uniform walking."),
        _tick(5, "2026-12-18T12:00:00+05:30", "garage", 76.0, 22.0, "Blue Ford F150 spotted parked near garage."),
        _tick(6, "2026-12-18T15:40:00+05:30", "north_fence", 28.0, 84.0, "Perimeter along north fence clear; no motion detected."),
    ]
    truth = {
        "scenario": "normal_day",
        "expected_entities": [
            {"id": "car_silver_civic", "type": "car", "attrs": {"color": "silver", "make": "Honda", "model": "Civic"}, "visits": 1},
            {"id": "van_white_sprinter", "type": "van", "attrs": {"color": "white", "make": "Mercedes", "model": "Sprinter"}, "visits": 1},
            {"id": "person_delivery_1", "type": "person", "attrs": {"clothing": "delivery uniform"}, "visits": 1},
            {"id": "truck_blue_f150", "type": "truck", "attrs": {"color": "blue", "make": "Ford", "model": "F150"}, "visits": 1},
        ],
        "expected_alerts": [],
        "expected_non_alerts": [{"rule_id": "LOITER", "zone": "loading_dock"}],
        "queries": [
            {"q": "show all truck events", "frame_ids": [5]},
            {"q": "main gate morning", "frame_ids": [2]},
        ],
    }
    return ticks, truth, "Routine daytime staff arrival, delivery van, and blue F150 with zero alerts."


def _build_midnight_loiter(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ticks = [
        _tick(1, "2026-12-18T23:58:00+05:30", "main_gate", 14.0, 12.0, "Drone patrolling main gate; area clear."),
        _tick(2, "2026-12-18T23:59:59+05:30", "main_gate", 14.5, 11.5, "Person in dark hoodie walking up to main gate."),
        _tick(3, "2026-12-19T00:00:30+05:30", "main_gate", 14.2, 11.8, "Person in dark hoodie standing near main gate, pacing."),
        _tick(4, "2026-12-19T00:01:00+05:30", "main_gate", 14.2, 11.8, "Person in dark hoodie loitering at main gate."),
        _tick(5, "2026-12-19T00:02:30+05:30", "main_gate", 14.0, 12.0, "Person in dark hoodie still standing at main gate."),
        _tick(6, "2026-12-19T00:04:00+05:30", "main_gate", 14.0, 12.0, "Main gate now clear; person departed."),
    ]
    truth = {
        "scenario": "midnight_loiter",
        "expected_entities": [
            {"id": "person_hoodie_1", "type": "person", "attrs": {"clothing": "dark hoodie"}, "visits": 1}
        ],
        "expected_alerts": [
            {"rule_id": "LOITER", "zone": "main_gate", "min_severity": "HIGH", "window_start": "2026-12-18T23:59:59+05:30", "window_end": "2026-12-19T00:03:00+05:30"}
        ],
        "expected_non_alerts": [],
        "queries": [
            {"q": "person at main gate midnight", "frame_ids": [2, 3, 4, 5]},
            {"q": "after midnight frames", "frame_ids": [3, 4, 5, 6]},
        ],
    }
    return ticks, truth, "Midnight intruder in dark hoodie crossing 23:59:59 -> 00:00:00 boundary at main gate."


def _build_noon_loiter_benign(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ticks = [
        _tick(1, "2026-12-19T12:00:00+05:30", "main_gate", 14.0, 12.0, "Person in delivery uniform standing near main gate."),
        _tick(2, "2026-12-19T12:01:00+05:30", "main_gate", 14.1, 12.1, "Person in delivery uniform loitering at main gate waiting for gate release."),
        _tick(3, "2026-12-19T12:02:00+05:30", "main_gate", 14.1, 12.1, "Person in delivery uniform still standing by main gate."),
        _tick(4, "2026-12-19T12:03:30+05:30", "main_gate", 14.0, 12.0, "Person in delivery uniform walking toward loading dock."),
    ]
    truth = {
        "scenario": "noon_loiter_benign",
        "expected_entities": [
            {"id": "person_delivery_noon", "type": "person", "attrs": {"clothing": "delivery uniform"}, "visits": 1}
        ],
        "expected_alerts": [],
        "expected_non_alerts": [{"rule_id": "LOITER", "zone": "main_gate", "forbidden_min_severity": "HIGH"}],
        "queries": [
            {"q": "delivery uniform at noon", "frame_ids": [1, 2, 3, 4]},
        ],
    }
    return ticks, truth, "Daytime delivery driver dwelling at main gate at 12:00; tests context-sensitive low severity."


def _build_messy_inputs(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ordered = [
        _tick(1, "2026-12-18T23:59:50+05:30", "main_gate", 12.0, 10.0, "Reddish pickup F-150 idling near main gate."),
        _tick(2, "2026-12-19T00:00:10+05:30", "loading_dock", 70.0, 74.0, "White lorry parked at loading dock; person in high-vis vest standing nearby."),
        _tick(3, "2026-12-19T00:00:30+05:30", "garage", 75.0, 20.0, "   ", omit_telemetry=True),
        _tick(4, "2026-12-19T00:01:00+05:30", "garage", 75.0, 20.0, "Blue truck leaving garage."),
    ]
    # Deliberately introduce duplicate frame_id=1 and out-of-order sequence
    ticks = [ordered[2], ordered[0], ordered[3], ordered[0], ordered[1]]
    truth = {
        "scenario": "messy_inputs",
        "expected_entities": [
            {"id": "truck_red_f150", "type": "truck", "attrs": {"color": "red", "model": "F150"}, "visits": 1},
            {"id": "truck_white_lorry", "type": "truck", "attrs": {"color": "white"}, "visits": 1},
            {"id": "person_hivis", "type": "person", "attrs": {"clothing": "high-vis vest"}, "visits": 1},
            {"id": "truck_blue", "type": "truck", "attrs": {"color": "blue"}, "visits": 1},
        ],
        "expected_alerts": [],
        "expected_non_alerts": [],
        "queries": [
            {"q": "show all truck events", "frame_ids": [1, 2, 4]},
        ],
    }
    return ticks, truth, "Noisy synonyms (pickup, F-150, lorry), missing telemetry, empty text, duplicate and out-of-order frames."


def _build_repeat_vehicle(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ticks = [
        _tick(1, "2026-12-18T09:00:00+05:30", "main_gate", 14.0, 12.0, "Blue Ford F150 entering through main gate."),
        _tick(2, "2026-12-18T09:02:00+05:30", "garage", 78.0, 22.0, "Blue Ford F150 parked at garage."),
        _tick(3, "2026-12-18T09:10:00+05:30", "main_gate", 14.0, 12.0, "Main gate clear; compound quiet."),
        _tick(4, "2026-12-18T14:30:00+05:30", "main_gate", 14.0, 12.0, "Blue Ford F150 entering through main gate."),
        _tick(5, "2026-12-18T14:32:00+05:30", "garage", 78.0, 22.0, "Blue Ford F150 idling near garage."),
    ]
    truth = {
        "scenario": "repeat_vehicle",
        "expected_entities": [
            {"id": "truck_blue_f150", "type": "truck", "attrs": {"color": "blue", "make": "Ford", "model": "F150"}, "visits": 2}
        ],
        "expected_alerts": [
            {"rule_id": "REPEAT_VISIT", "zone": "main_gate", "min_severity": "INFO"}
        ],
        "expected_non_alerts": [],
        "queries": [
            {"q": "show all truck events", "frame_ids": [1, 2, 4, 5]},
        ],
    }
    return ticks, truth, "Blue Ford F150 enters twice (09:00 and 14:30) separated by >5h; tests visit segmentation."


def _build_lookalikes(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ticks = [
        _tick(1, "2026-12-18T10:00:00+05:30", "main_gate", 14.0, 12.0, "Blue Ford F150 entering main gate."),
        _tick(2, "2026-12-18T10:04:00+05:30", "garage", 78.0, 22.0, "Blue Ford Ranger parked near garage."),
        _tick(3, "2026-12-18T11:10:00+05:30", "loading_dock", 72.0, 74.0, "White Mercedes Sprinter van plate VN-101 parked at loading dock."),
        _tick(4, "2026-12-18T11:12:00+05:30", "main_gate", 14.0, 12.0, "White Ford Transit van plate VN-202 entering main gate."),
    ]
    truth = {
        "scenario": "lookalikes",
        "expected_entities": [
            {"id": "truck_blue_f150", "type": "truck", "attrs": {"color": "blue", "make": "Ford", "model": "F150"}, "visits": 1},
            {"id": "truck_blue_ranger", "type": "truck", "attrs": {"color": "blue", "make": "Ford", "model": "Ranger"}, "visits": 1},
            {"id": "van_white_101", "type": "van", "attrs": {"color": "white", "make": "Mercedes", "model": "Sprinter", "plate": "VN-101"}, "visits": 1},
            {"id": "van_white_202", "type": "van", "attrs": {"color": "white", "make": "Ford", "model": "Transit", "plate": "VN-202"}, "visits": 1},
        ],
        "expected_alerts": [],
        "expected_non_alerts": [],
        "queries": [
            {"q": "show all truck events", "frame_ids": [1, 2]},
            {"q": "white van", "frame_ids": [3, 4]},
        ],
    }
    return ticks, truth, "Look-alike vehicles (blue F150 vs Ranger, two white vans with distinct plates); tests false-merge prevention."


def _build_telemetry_faults(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ticks = [
        _tick(1, "2026-12-18T14:00:00+05:30", "north_fence", 25.0, 82.0, "Routine patrol along north fence.", alt_m=32.0, battery_pct=18, gps_ok=True, docked=False),
        _tick(2, "2026-12-18T14:01:00+05:30", "north_fence", 26.0, 82.0, "Drone hovering near north fence.", alt_m=32.0, battery_pct=17, gps_ok=False, docked=False),
        _tick(3, "2026-12-18T14:02:00+05:30", "garage", 78.0, 22.0, "Patrol over garage.", alt_m=72.0, battery_pct=16, gps_ok=True, docked=False),
        _tick(4, "2026-12-18T14:03:00+05:30", "garage", 78.0, 22.0, "Camera view over garage clear.", omit_telemetry=True),
        _tick(5, "2026-12-18T14:06:00+05:30", "dock", 50.0, 50.0, "Drone docked on charging pad.", alt_m=0.0, battery_pct=24, gps_ok=True, docked=True),
    ]
    truth = {
        "scenario": "telemetry_faults",
        "expected_entities": [],
        "expected_alerts": [
            {"rule_id": "BATTERY_LOW", "zone": "north_fence", "min_severity": "HIGH"},
            {"rule_id": "GPS_LOSS", "zone": "north_fence", "min_severity": "HIGH"},
            {"rule_id": "ALTITUDE_BREACH", "zone": "garage", "min_severity": "MEDIUM"},
            {"rule_id": "TELEMETRY_GAP", "zone": "unknown", "min_severity": "MEDIUM"},
        ],
        "expected_non_alerts": [],
        "queries": [
            {"q": "north fence patrol", "frame_ids": [1, 2]},
        ],
    }
    return ticks, truth, "Drone health faults: low battery away from dock, GPS loss, >60m altitude breach, and missing telemetry."


def _build_sensor_conflict(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ticks = [
        _tick(1, "2026-12-18T13:10:00+05:30", "garage", 78.0, 22.0, "Blue Ford F150 parked at main gate."),
        _tick(2, "2026-12-18T13:12:00+05:30", "main_gate", 14.0, 12.0, "Person in high-vis vest walking near north fence."),
    ]
    truth = {
        "scenario": "sensor_conflict",
        "expected_entities": [
            {"id": "truck_blue_f150", "type": "truck", "attrs": {"color": "blue", "make": "Ford", "model": "F150"}, "visits": 1},
            {"id": "person_hivis", "type": "person", "attrs": {"clothing": "high-vis vest"}, "visits": 1},
        ],
        "expected_alerts": [
            {"rule_id": "SENSOR_CONFLICT", "zone": "garage", "min_severity": "MEDIUM"},
            {"rule_id": "SENSOR_CONFLICT", "zone": "main_gate", "min_severity": "MEDIUM"},
        ],
        "expected_non_alerts": [],
        "queries": [
            {"q": "show all truck events", "frame_ids": [1]},
        ],
    }
    return ticks, truth, "Telemetry zone contradicts frame visual zone; tests SENSOR_CONFLICT alert and trust downgrade."


def _build_emergency(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ticks = [
        _tick(1, "2026-12-18T16:20:00+05:30", "garage", 78.0, 22.0, "Heavy smoke and fire near garage bay."),
        _tick(2, "2026-12-18T16:25:00+05:30", "loading_dock", 72.0, 74.0, "Worker collapsed motionless on ground at loading dock."),
        _tick(3, "2026-12-19T01:15:00+05:30", "main_gate", 14.0, 12.0, "Main gate forced open at night; person in dark hoodie entering."),
    ]
    truth = {
        "scenario": "emergency",
        "expected_entities": [
            {"id": "hazard_garage", "type": "hazard", "attrs": {}, "visits": 1},
            {"id": "person_collapsed", "type": "person", "attrs": {}, "visits": 1},
            {"id": "person_forced_gate", "type": "person", "attrs": {"clothing": "dark hoodie"}, "visits": 1},
        ],
        "expected_alerts": [
            {"rule_id": "HAZARD", "zone": "garage", "min_severity": "CRITICAL"},
            {"rule_id": "HAZARD", "zone": "loading_dock", "min_severity": "CRITICAL"},
            {"rule_id": "HAZARD", "zone": "main_gate", "min_severity": "CRITICAL"},
        ],
        "expected_non_alerts": [],
        "queries": [
            {"q": "smoke fire garage", "frame_ids": [1]},
            {"q": "main gate forced open", "frame_ids": [3]},
        ],
    }
    return ticks, truth, "Three immediate CRITICAL safety hazards: garage fire/smoke, collapsed worker, and forced night gate."


def _build_long_day(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ist = timezone(timedelta(hours=5, minutes=30))
    start = datetime(2026, 12, 18, 6, 0, 0, tzinfo=ist)
    zones = [
        ("dock", 50.0, 50.0),
        ("main_gate", 14.0, 12.0),
        ("garage", 78.0, 22.0),
        ("loading_dock", 72.0, 74.0),
        ("north_fence", 28.0, 84.0),
    ]
    ticks: list[dict[str, Any]] = []
    fid = 1
    truck_frames: list[int] = []

    for minute in range(1440):
        ts = start + timedelta(minutes=minute)
        z_name, zx, zy = zones[minute % len(zones)]
        text = f"Perimeter patrol over {z_name.replace('_', ' ')}; sector clear."

        if minute == 180:  # 09:00
            z_name, zx, zy = ("main_gate", 14.0, 12.0)
            text = "Silver Honda Civic entering main gate."
        elif minute == 240:  # 10:00
            z_name, zx, zy = ("garage", 78.0, 22.0)
            text = "Blue Ford F150 parked at garage."
            truck_frames.append(fid)
        elif minute == 360:  # 12:00
            z_name, zx, zy = ("loading_dock", 72.0, 74.0)
            text = "White Mercedes Sprinter van plate VN-101 parked at loading dock; person in delivery uniform unloading."
        elif minute == 600:  # 16:00
            z_name, zx, zy = ("main_gate", 14.0, 12.0)
            text = "Blue Ford F150 entering through main gate."
            truck_frames.append(fid)
        elif minute in {1140, 1141, 1142, 1143}:  # 01:00 next day
            z_name, zx, zy = ("main_gate", 14.0, 12.0)
            text = "Person in dark hoodie loitering near main gate."
        elif minute == 1144:
            z_name, zx, zy = ("main_gate", 14.0, 12.0)
            text = "Main gate clear; intruder departed."

        ticks.append(_tick(fid, ts.isoformat(), z_name, zx, zy, text, alt_m=30.0 if z_name != "dock" else 0.0, docked=(z_name == "dock")))
        fid += 1

        # Add burst sub-minute frames to exceed 2000 frames total
        if minute % 2 == 0 and len(ticks) < 2040:
            burst_ts = ts + timedelta(seconds=20)
            bz_name, bzx, bzy = rng.choice(zones)
            b_text = f"Burst scan over {bz_name.replace('_', ' ')}; no anomalies."
            if minute == 500:
                bz_name, bzx, bzy = ("loading_dock", 72.0, 74.0)
                b_text = "Reddish pickup lorry passing loading dock."
                truck_frames.append(fid)
            ticks.append(_tick(fid, burst_ts.isoformat(), bz_name, bzx, bzy, b_text, alt_m=32.0 if bz_name != "dock" else 0.0, docked=(bz_name == "dock")))
            fid += 1

    truth = {
        "scenario": "long_day",
        "expected_entities": [
            {"id": "car_silver_civic", "type": "car", "attrs": {"color": "silver", "make": "Honda", "model": "Civic"}, "visits": 1},
            {"id": "truck_blue_f150", "type": "truck", "attrs": {"color": "blue", "make": "Ford", "model": "F150"}, "visits": 2},
            {"id": "van_white_101", "type": "van", "attrs": {"color": "white", "make": "Mercedes", "model": "Sprinter", "plate": "VN-101"}, "visits": 1},
            {"id": "person_delivery", "type": "person", "attrs": {"clothing": "delivery uniform"}, "visits": 1},
            {"id": "truck_red_lorry", "type": "truck", "attrs": {"color": "red"}, "visits": 1},
            {"id": "person_hoodie", "type": "person", "attrs": {"clothing": "dark hoodie"}, "visits": 1},
        ],
        "expected_alerts": [
            {"rule_id": "LOITER", "zone": "main_gate", "min_severity": "HIGH"}
        ],
        "expected_non_alerts": [],
        "queries": [
            {"q": "show all truck events", "frame_ids": truck_frames},
        ],
    }
    return ticks, truth, "24-hour patrol + bursts (2,040 frames) for latency, retrieval, and long-context scaling tests."


def _build_held_out_night_yard(rng: random.Random) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    ticks = [
        _tick(1, "2026-12-18T11:00:00+05:30", "loading_dock", 72.0, 74.0, "Person in delivery uniform standing near loading dock."),
        _tick(2, "2026-12-18T11:02:00+05:30", "loading_dock", 72.0, 74.0, "Person in delivery uniform loitering by loading dock."),
        _tick(3, "2026-12-18T13:15:00+05:30", "main_gate", 14.0, 12.0, "Black Toyota Hilux pickup entering main gate."),
        _tick(4, "2026-12-18T17:45:00+05:30", "garage", 78.0, 22.0, "Black Toyota Hilux pickup parked at garage."),
        _tick(5, "2026-12-19T00:40:00+05:30", "north_fence", 28.0, 84.0, "Person in jacket crouching near north fence."),
        _tick(6, "2026-12-19T00:41:30+05:30", "north_fence", 28.0, 84.0, "Person in jacket loitering along north fence."),
        _tick(7, "2026-12-19T00:42:00+05:30", "north_fence", 28.0, 84.0, "North fence now clear; intruder departed."),
    ]
    truth = {
        "scenario": "held_out_night_yard",
        "held_out": True,
        "expected_entities": [
            {"id": "person_delivery_ho", "type": "person", "attrs": {"clothing": "delivery uniform"}, "visits": 1},
            {"id": "truck_black_hilux", "type": "truck", "attrs": {"color": "black", "make": "Toyota", "model": "Hilux"}, "visits": 2},
            {"id": "person_jacket_ho", "type": "person", "attrs": {"clothing": "jacket"}, "visits": 1},
        ],
        "expected_alerts": [
            {"rule_id": "REPEAT_VISIT", "zone": "garage", "min_severity": "INFO"},
            {"rule_id": "AFTER_HOURS_PRESENCE", "zone": "north_fence", "min_severity": "HIGH"},
            {"rule_id": "LOITER", "zone": "north_fence", "min_severity": "HIGH"},
        ],
        "expected_non_alerts": [
            {"rule_id": "LOITER", "zone": "loading_dock", "forbidden_min_severity": "HIGH"},
        ],
        "queries": [
            {"q": "show all truck events", "frame_ids": [3, 4]},
            {"q": "north fence midnight", "frame_ids": [5, 6, 7]},
        ],
    }
    return ticks, truth, "Held-out validation scenario combining noon delivery, repeat Hilux pickup, and night fence loiterer."


SCENARIO_BUILDERS = {
    "normal_day": (101, _build_normal_day),
    "midnight_loiter": (102, _build_midnight_loiter),
    "noon_loiter_benign": (103, _build_noon_loiter_benign),
    "messy_inputs": (104, _build_messy_inputs),
    "repeat_vehicle": (105, _build_repeat_vehicle),
    "lookalikes": (106, _build_lookalikes),
    "telemetry_faults": (107, _build_telemetry_faults),
    "sensor_conflict": (108, _build_sensor_conflict),
    "emergency": (109, _build_emergency),
    "long_day": (110, _build_long_day),
    "held_out_night_yard": (111, _build_held_out_night_yard),
}


def generate_all(output_dir: Path = DEFAULT_SCENARIOS_DIR) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    readme_lines = ["# Simulated Scenarios", ""]
    for name, (seed, builder) in SCENARIO_BUILDERS.items():
        rng = random.Random(seed)
        ticks, truth, summary = builder(rng)
        jsonl_path = output_dir / f"{name}.jsonl"
        truth_path = output_dir / f"{name}.truth.json"
        with jsonl_path.open("w", encoding="utf-8", newline="\n") as fh:
            for item in ticks:
                fh.write(json.dumps(item, separators=(",", ":")) + "\n")
        truth_path.write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")
        readme_lines.append(f"- **{name}**: {summary}")
    (output_dir / "README.md").write_text("\n".join(readme_lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate deterministic simulated drone scenarios.")
    parser.add_argument("--all", action="store_true", help="Regenerate all scenarios.")
    parser.add_argument("--out", type=Path, default=DEFAULT_SCENARIOS_DIR, help="Output directory.")
    args = parser.parse_args()
    if args.all:
        generate_all(args.out)


if __name__ == "__main__":
    main()
