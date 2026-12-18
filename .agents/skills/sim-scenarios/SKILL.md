---
name: sim-scenarios
description: Generate simulated drone telemetry plus frame-description scenarios with separate ground-truth labels, noisy phrasing and emergency cases. Use when creating, extending or debugging demo data or test data for the drone agent.
---

# Simulated scenarios

## Goal
Data good enough that a correct system and a lazy system score differently. Easy data makes every result meaningless.

## Layout
- `data/scenarios/<name>.jsonl`: pipeline INPUT only, one tick per line.
- `data/scenarios/<name>.truth.json`: ground truth. The pipeline must never read it; only `eval/` and tests do.
- `data/property.json`: zones with x/y polygons (for the map), sensitivity per zone, business hours, timezone, allowlisted vehicles.
- `data/gen/`: seeded generator (`random.Random(seed)`), so reruns are identical.

## Tick schema (input)
```json
{"frame_id": 12, "ts": "2026-12-19T00:01:00+05:30",
 "telemetry": {"zone": "main_gate", "x": 12.4, "y": 3.1, "alt_m": 38.0, "battery_pct": 71, "gps_ok": true, "docked": false},
 "frame_text": "A person in a dark hoodie is standing close to the main gate, not moving."}
```
Telemetry may be missing or stale on some ticks. That is intentional.

## Truth schema
Entities (stable ids, attributes), expected alerts (rule_id, time window, min severity), expected NON-alerts, expected visit counts per entity, and 5+ query/answer pairs ("show all truck events" -> frame_ids).

## Required scenario set (minimum)
1. normal_day: staff cars, a delivery, drone patrol. Few or no alerts.
2. midnight_loiter: person dwelling at main gate after hours. Must alert, severity rises with dwell time.
3. noon_loiter_benign: SAME behaviour at noon with a delivery uniform. Must NOT be high severity. This proves context-sensitivity.
4. repeat_vehicle: blue Ford F150 enters twice, leaves in between. Visit count must be 2.
5. lookalikes: blue F150 vs blue Ranger, two white vans. Tests false merges.
6. telemetry_faults: low battery away from dock, GPS loss, altitude breach, telemetry gap.
7. sensor_conflict: telemetry says garage, frame text says main gate.
8. emergency: smoke/fire near garage, person collapsed on ground, gate forced open at night.
9. messy_inputs: typos, synonyms ("pickup", "F-150", "lorry", "truck"), duplicate frames, out-of-order frames, empty frames.
10. long_day: generated 24h at 1 frame/min plus bursts (>= 2000 frames). Used for latency and context-scaling tests.

## Phrasing variety
Use template pools with synonyms and a small amount of hand-written noise. For extra realism, paraphrase once with an LLM and CACHE the output to a file so runs are deterministic. Never call an LLM at test time to generate inputs.

## Done when
- `python -m data.gen --all` regenerates everything byte-identically.
- Each scenario has a one-line description in `data/scenarios/README.md` saying what it is designed to catch.
