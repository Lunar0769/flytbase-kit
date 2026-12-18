# Architecture: Drone Security Analyst Agent

## 1. System Overview & Data Flow

```mermaid
flowchart TD
    FS["FrameSource (JSONL Scenarios / Live Inject API)"] --> TB["Time-Order Buffer (Sort by frame ts in PROPERTY_TZ)"]
    TB --> PER["Perception (Gemini Structured Extractor / Deterministic Fallback)"]
    PER --> EM["EntityMemory (Hard Gates, Soft Score, Visit Segmentation)"]
    EM --> EL["EventLog (Human-readable timestamped facts)"]
    EM --> RE["RulesEngine (Streaming State Machine + Context Modifiers)"]
    TB --> RE
    PER --> IDX["SQLite WAL + FTS5 Index (frames, detections, events, alerts, entities, visits)"]
    EM --> IDX
    EL --> IDX
    RE --> IDX
    IDX --> QA["QueryAgent (Tool-Calling SQL/FTS5 -> Gemini or Template Synthesis)"]
    IDX --> API["FastAPI Server + Rate Limiter + Size Caps"]
    QA --> API
    API --> UI["Static Single-Page Ops Dashboard (SVG Map, Replay, Alerts, Chat, Inject)"]
```

---

## 2. Pipeline Components

1. **FrameSource & Time-Order Buffer (`pipeline/ingest.py`)**
   - Reads simulated ticks `(frame_id, ts, telemetry, frame_text)` or live injected frames from the dashboard.
   - Never reads `*.truth.json` (strictly isolated to `eval/` and `tests/`).
   - Normalizes `ts` into `ZoneInfo(PROPERTY_TZ)` and maintains a small sliding timestamp buffer (`reorder_window_s`) so out-of-order frames are processed chronologically across `23:59:59 -> 00:00:00`.

2. **Perception Layer (`pipeline/perception.py`)**
   - Defines `PerceptionProvider` interface returning normalized `Detection` objects (`object_type, color, make, model, clothing, activity, zone_mentioned, hazard_flags, confidence`).
   - **Deterministic Fallback (always available):** Normalization rules + synonym ontology (`pickup`, `f-150`, `lorry` -> `truck`; `sedan`, `suv` -> `car`), attribute extraction, and hazard keyword detection (`smoke`, `fire`, `collapsed`, `forced open`).
   - **Gemini Path (optional when `GEMINI_API_KEY` is set):** Structured JSON extraction with schema validation, falling back cleanly on timeout, quota error, or malformed output.

3. **Entity Memory & Visit Segmentation (`pipeline/memory.py`)**
   - **Matching:**
     1. *Hard gates:* `object_type` must match; conflicting strong attributes (`color`, `make/model`, `plate`) block merges (preventing `blue F150` + `blue Ranger` or two distinct `white vans` from collapsing).
     2. *Soft score:* weighted match on attributes + recency decay + zone adjacency.
     3. *Thresholds:* `>= merge_threshold` merges into existing `entity_id`; `< split_threshold` creates a new entity; intermediate band creates a new entity flagged with `maybe_same_as` for auditability.
   - **Visit Segmentation:** If `(frame_ts - last_seen_ts) > visit_gap_s`, closes the prior visit and increments `visits_today`. Tracks `dwell_seconds(entity, zone)` from continuous sightings.
   - **Hierarchical Memory:** Streaming 1-minute -> hour -> day summaries stored in `summaries` for compact Q&A context; **never** used to compute counts or trigger alerts.

4. **Streaming Rules Engine (`pipeline/rules.py`)**
   - Rules are declarative configs (`rule_id, applies_to, condition, base_severity, modifiers, cooldown_s, recommendation`).
   - Evaluates on every frame using structured `EntityMemory` context (`dwell_seconds`, `visits_today`, `is_familiar`) + `property.json` (`zone_sensitivity`, `business_hours`) + telemetry health.
   - **Context Modifiers:** Same loitering behavior shifts from `INFO/LOW` (business hours + delivery uniform) to `HIGH/CRITICAL` (after hours + sensitive zone + unfamiliar entity).
   - **Dedupe & Escalation:** Keyed on `(rule_id, entity_id, zone)`. Updates `evidence_frame_ids` and duration while open; escalates severity when dwell crosses higher thresholds; closes when entity exits.
   - **Health & Integrity Rules:** `BATTERY_LOW` (away from dock), `GPS_LOSS`, `ALTITUDE_BREACH`, `TELEMETRY_GAP`, and `SENSOR_CONFLICT` (telemetry `zone` != frame-mentioned `zone`).

---

## 3. Storage & Frame-by-Frame Index (`storage/db.py`)

Single SQLite database in **WAL mode** (`PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000;`) with an application write lock for safe concurrent web requests:
- `frames(frame_id PK, ts, ts_epoch, zone, telemetry_json, caption, segment_id)` — indexed on `(ts_epoch)`, `(zone, ts_epoch)`.
- `detections(id PK, frame_id, entity_id, type, canonical_type, attrs_json, zone, confidence)` — indexed on `(canonical_type)`, `(entity_id)`.
- `entities(entity_id PK, type, attrs_json, first_seen_ts, last_seen_ts, state, visits_today, maybe_same_as, is_familiar)`.
- `visits(id PK, entity_id, enter_ts, exit_ts, zones_json)`.
- `events(id PK, frame_id, ts, kind, entity_id, zone, text)`.
- `alerts(id PK, rule_id, severity, status, entity_id, zone, opened_ts, updated_ts, closed_ts, evidence_frame_ids_json, explanation, why_not_higher, recommended_action)`.
- `frames_fts` (`FTS5`, porter tokenizer) indexing `caption + canonical_type + flattened_attrs + zone` so `"truck"` matches `"F-150"` / `"pickup"` / `"lorry"` via perception-time synonym expansion.
- `summaries(id PK, level, start_ts, end_ts, text)` — 1-min / hour / day summaries for Q&A.

---

## 4. Query Agent & API Surface (`api/app.py`, `pipeline/query_agent.py`)

- **Tool-Calling QueryAgent:** Parses intent/time/object filters (`by_time`, `by_object`, `timeline`, `search`, `stats`), fetches exact structured rows + FTS5 matches from SQLite, then formats a concise answer citing `frame_id`s (via Gemini if key is healthy, or deterministic template synthesis in fallback mode).
- **Hardening:**
  - Startup check: if `frames` is empty (e.g., fresh container / wiped ephemeral disk), idempotently loads and replays the default demo scenario.
  - Per-IP sliding-window rate limiter (`LLM_RATE_LIMIT`, e.g., 20 req/min) + input length caps (`frame_text <= 500 chars`, `question <= 300 chars`) + max injected-frame cap per session/DB (`<= 5000` rows) to prevent memory/disk abuse.
  - `/healthz` reports DB status, active scenario, and `llm_mode` (`"gemini"` vs `"deterministic_fallback"`).

---

## 5. Deployment Architecture

- **One Docker Container:** `python:3.11-slim` running `uvicorn api.app:app --host 0.0.0.0 --port $PORT`.
- FastAPI serves both JSON API routes and the static single-page HTML/CSS/JS dashboard (`static/index.html`).
- Env-only configuration: `GEMINI_API_KEY` (optional), `PROPERTY_TZ` (default `Asia/Kolkata`), `LLM_RATE_LIMIT`, `DB_PATH`.

---

## 6. How This Scales (10x / 100x Path)

| Dimension | Current Prototype Limit | What Breaks First at 100x | Production Evolution Path |
|---|---|---|---|
| **Perception / VLM Cost** | 1 text tick/min (~1,440/day) | Calling a VLM on 100 drones x 1 fps = 8.64M frames/day (prohibitive cost & latency) | Edge motion/YOLO pre-filter on drone/dock -> keyframe sampling on scene change -> batch VLM only on novel/ambiguous crops |
| **Ingest & Compute** | In-process FastAPI + asyncio lock | Single-process CPU saturates during burst replays or multi-drone streams | Kafka / Redis Streams ingest queue -> stateless perception workers partitioned by `property_id` |
| **Storage & Index** | Single SQLite WAL file (~100k frames OK) | Concurrent writes across 100 drones hit SQLite single-writer bottleneck | PostgreSQL + `pgvector` (sharded by `property_id` + date), TimescaleDB for high-rate telemetry, S3/GCS for raw video clips |
| **Long Context** | 1-min -> hour -> day summaries in SQLite | Full-day raw frame dump overflows LLM context window | Hierarchical summaries + SQL/FTS5 pre-retrieval keeping Q&A prompt tokens O(log N) / constant |
| **Alert Fan-Out** | Single-property in-DB state machine | Guard dispatch spam across 100 properties | Rule state per `(property_id, drone_id)` in Redis + webhook/SMS escalation router with maintenance-window suppression |
