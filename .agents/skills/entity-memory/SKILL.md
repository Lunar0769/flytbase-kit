---
name: entity-memory
description: Design and implement entity re-identification, visit segmentation, dwell time and hierarchical context memory so the agent reasons across the whole video. Use when working on tracking vehicles/people across frames, "entered twice today" logic, or long-context summaries.
---

# Entity memory and long-context reasoning

This is the 25% "keeps and uses context across the whole video" criterion. A per-frame detector with a log file does not meet it.

## Model
- `entities`: id, type (vehicle/person/object), attrs (color, make, model, plate, clothing, size), first_seen, last_seen, state (present/absent), confidence, `maybe_same_as`.
- `sightings`: entity_id, frame_id, ts, zone, confidence.
- `visits`: entity_id, enter_ts, exit_ts, zones_visited. A new visit starts when the entity reappears after `visit_gap_s` of absence. This is what makes "entered twice today" computable.

## Matching (incoming detection -> existing entity)
1. Hard gates: type must match. Conflicting strong attributes (different color, different plate) block a merge.
2. Soft score: weighted attribute agreement (make/model/plate high, clothing medium), recency decay, zone adjacency.
3. Bands: above `merge_threshold` merge; below `split_threshold` create a new entity; in between create a new entity with `maybe_same_as` set (or ask an LLM adjudicator, with fallback to the conservative choice).
4. Tradeoff to state in the report: false merge inflates repeat-visit counts and hides a second intruder; false split undercounts and spams. Make thresholds config values and tune them in an experiment.

## Derived context available to rules
`dwell_seconds(entity, zone)`, `visits_today(entity)`, `first_seen_today(entity)`, `is_familiar(entity)` (seen on previous days / allowlisted), `last_zone(entity)`.

## Hierarchical memory
frame -> 1-minute segment summary -> hour summary -> day summary. Plus a small "salient facts" store (alerts, first-seen entities, anomalies).
Rule: alerts, counts and entity facts come from structured tables. Summaries are lossy and exist only to give the Q&A agent compact context. Never derive a count from a summary.

## Q&A context assembly
Do not stuff all frames into the prompt. Route the question: structured SQL/tool call first, then fetch the relevant segments/frames, then answer with cited frame ids. Measure token cost for the long_day scenario in an experiment.

## Done when
- repeat_vehicle scenario yields visit count 2 for the F150 and the lookalikes scenario does not merge distinct vehicles (tests exist).
- Memory survives a restart (persisted in SQLite) and handles out-of-order frames by sorting on ts within a small buffer.
