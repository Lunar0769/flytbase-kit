---
name: alert-rules
description: Define context-sensitive security and safety alert rules with severity, dedupe, escalation and recommended actions. Use when writing, changing or testing the rules engine, alert text, or recommendations.
---

# Alert rules engine

## Principle
Same behaviour, different risk. Severity = f(zone sensitivity, time of day vs business hours, entity familiarity, dwell/duration, telemetry health). A loitering person at noon in a delivery uniform is not a midnight loiterer.

## Rule format
Rules are data (dataclass/YAML) plus a small evaluator, not a pile of if-statements:
`id, description, applies_to(type, zone), window, condition, base_severity, modifiers, cooldown, recommendation`.

## Minimum rule set
Security
- `LOITER`: person dwell in a zone >= T. Higher severity after hours / sensitive zone / unfamiliar.
- `AFTER_HOURS_PRESENCE`: any person or non-allowlisted vehicle in a restricted zone outside business hours.
- `REPEAT_VISIT`: same vehicle >= N visits in a day (info to medium).
- `UNKNOWN_VEHICLE_NIGHT`: unfamiliar vehicle after hours.
Safety
- `HAZARD`: fire, smoke, person down, gate forced/open at night. CRITICAL. Never waits on an LLM.
Drone/system health
- `BATTERY_LOW` away from dock, `GPS_LOSS`, `ALTITUDE_BREACH`, `TELEMETRY_GAP`.
- `SENSOR_CONFLICT`: telemetry zone disagrees with frame content. Treat as a data-integrity alert, and lower trust in that frame.

## Alert behaviour
- Streaming: an alert fires on the frame that crosses the threshold, not in a post-hoc batch. Test the latency in frames.
- Dedupe: one open alert per (rule, entity, zone). Update duration instead of re-firing. Escalate severity when dwell crosses the next threshold. Close when the entity leaves.
- Every alert: `rule_id, severity, ts, zone, entity_id, evidence_frame_ids, explanation ("why this fired"), why_not_higher, recommended_action`.
- Recommendations are concrete and ordered, e.g. "Dispatch guard to main gate; keep drone on station; flag clip for review." Include optional `drone_task` (e.g. "reposition to garage for closer look") if implemented.

## Pitfalls to test explicitly
- Midnight boundary and timezone (property tz, not UTC, not wall clock).
- Alert spam from one long event.
- Benign look-alike events producing high severity (see noon_loiter_benign).
- Missing telemetry should degrade confidence, not crash.

## Experiment hook
Compare rules-only vs rules + LLM triage on the benign scenarios (false-positive rate) and on emergencies (recall, latency). Record in docs/EXPERIMENTS.md.
