# Feature Specification: Drone Security Analyst Agent

## 1. Who This Is For & Owner Value
**Target User:** A property/yard operations manager (commercial warehouse yard, solar/equipment compound, or rural estate) operating a dock-based autonomous patrol drone.

**What the Owner Actually Loses Sleep Over:**
1. **Silent after-hours intrusions & casing:** Someone dwelling near the main gate at 00:01, or an unfamiliar pickup entering twice in one day without triggering a dumb motion sensor.
2. **Life-safety & property emergencies:** Fire/smoke near a garage, a person collapsed on the tarmac, or a gate forced open at night going undetected until morning.
3. **Alert fatigue & blind spots:** A daytime delivery driver in uniform triggering the same "CRITICAL LOITER" alarm as a midnight intruder, or a drone losing GPS / misreporting its zone while an operator thinks the perimeter is covered.

**Value Proposition:** Instead of dumping raw telemetry and thousands of frame logs on the owner, the agent maintains **cross-frame entity memory** and **context-sensitive judgment**—logging structured observations, distinguishing benign daytime activity from genuine threats, catching sensor contradictions, and issuing deduplicated alerts with concrete next actions and cited frame evidence.

---

## 2. Core Requirements & Acceptance Criteria

### Requirement 1: Context-Preserving Perception & Entity Memory
The agent ingests timestamped drone telemetry (`zone, x, y, alt_m, battery_pct, gps_ok, docked`) and frame descriptions (`frame_id, ts, frame_text`), extracts structured detections, and maintains persistent entity identity and visit history across the entire day.
- **Time source:** All event, dwell, and business-hours calculations use the **frame's timestamp** interpreted in the configured `PROPERTY_TZ`, never the host wall clock. Out-of-order frames are buffered briefly and sorted by `ts`.
- **Re-identification & Look-alike Isolation:** Entities are matched using hard attribute gates (type, conflicting color/make/model/plate) plus weighted soft scoring. Distinct look-alikes (e.g., `blue Ford F150` vs `blue Ford Ranger`, or two `white vans`) must not be falsely merged.
- **Visit Segmentation:** Re-appearance after `visit_gap_s` starts a new visit, enabling structured facts such as `"blue Ford F150 entered twice today"`.
- **Acceptance Criteria:**
  - `test_truck_logged_correctly`: Noisy truck phrasing (`"pickup"`, `"F-150"`, `"lorry"`) logs normalized vehicle type and attributes with frame timestamp.
  - `test_repeat_vehicle_counts_two_visits`: Two separated appearances yield `visits == 2` in structured storage.
  - `test_lookalikes_not_merged`: Two similar vehicles remain distinct `entity_id`s.
  - State persists in SQLite across process restarts.

### Requirement 2: Streaming Context-Sensitive Alerting & Actionable Recommendations
Rules evaluate incrementally as each frame arrives (never post-hoc batch), computing severity from `(zone_sensitivity, time_of_day vs business_hours, entity_familiarity, dwell_seconds, telemetry_health)`.
- **Deduplication & Lifecycle:** At most one open alert per `(rule_id, entity_id, zone)`. Sustained dwell updates duration and escalates severity on threshold crossings; departure closes the alert.
- **Sensor Cross-Checking & Safety:** `SENSOR_CONFLICT` fires when telemetry zone disagrees with frame content. `HAZARD` (fire/smoke, person down, forced gate at night) fires `CRITICAL` immediately without waiting on an LLM.
- **Required Alert Fields:** `rule_id, severity, ts, zone, entity_id, evidence_frame_ids, explanation, why_not_higher, recommended_action`.
- **Acceptance Criteria:**
  - `test_alert_raised_at_midnight`: Person loitering at `main_gate` at `00:01` (and across `23:59:59 -> 00:00:00`) raises `HIGH`/`CRITICAL` with concrete recommendation and frame evidence.
  - `test_same_behaviour_noon_not_high_severity`: Same dwell at `12:00` in a delivery uniform does not raise `HIGH`/`CRITICAL`.
  - `test_no_alert_spam_on_dwell`: 10 consecutive loitering frames produce 1 deduplicated open alert (updated/escalated), not 10 alerts.
  - `test_sensor_conflict_flagged` & emergency latency `<= 1` frame.

### Requirement 3: Frame-by-Frame Index, Grounded Q&A & Resilient Ops Dashboard
Every frame, detection, event log line, and alert is indexed in SQLite + FTS5 for instant lookup by time window, object/attributes, entity timeline, and full-text search—exposed via API and a single-page dark ops dashboard.
- **Grounded Counts:** All counts, timelines, and entity facts come from structured SQL queries; LLM outputs are restricted to Q&A synthesis and human-readable summaries with cited `frame_id`s.
- **Zero-Key Resilience:** Every LLM path (perception fallback, summary banner, Q&A) has a deterministic fallback when `GEMINI_API_KEY` is missing, rate-limited, or fails. LLM endpoints enforce rate limits and input-size caps.
- **Acceptance Criteria:**
  - `test_query_all_truck_events`: Querying `"show all truck events"` returns exact ground-truth `frame_id`s including synonym phrasing (`"pickup"`, `"F-150"`, `"lorry"`).
  - `test_api_works_without_api_key`: All endpoints, dashboard replay, search, inject-a-frame, and Q&A return valid responses with `GEMINI_API_KEY` unset, clearly reporting `mode: "deterministic_fallback"`.
  - Public container `/healthz` returns `200 OK` and auto-seeds the default demo scenario on cold start.
