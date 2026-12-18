from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pipeline.models import Detection, EventRecord, FrameTick


class Database:
    """SQLite storage layer configured with WAL mode for safe concurrent reads."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS frames (
                    frame_id INTEGER PRIMARY KEY,
                    ts TEXT NOT NULL,
                    ts_epoch REAL NOT NULL,
                    zone TEXT NOT NULL,
                    telemetry_json TEXT,
                    caption TEXT NOT NULL,
                    provider_mode TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_frames_ts ON frames(ts_epoch);
                CREATE INDEX IF NOT EXISTS idx_frames_zone ON frames(zone, ts_epoch);

                CREATE TABLE IF NOT EXISTS entities (
                    entity_id TEXT PRIMARY KEY,
                    canonical_type TEXT NOT NULL,
                    attrs_json TEXT NOT NULL,
                    first_seen_ts TEXT NOT NULL,
                    first_seen_epoch REAL NOT NULL,
                    last_seen_ts TEXT NOT NULL,
                    last_seen_epoch REAL NOT NULL,
                    last_zone TEXT NOT NULL,
                    state TEXT NOT NULL,
                    visits_today INTEGER NOT NULL,
                    visit_date TEXT NOT NULL,
                    maybe_same_as TEXT,
                    is_familiar INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_entities_type ON entities(canonical_type);

                CREATE TABLE IF NOT EXISTS detections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    frame_id INTEGER NOT NULL REFERENCES frames(frame_id) ON DELETE CASCADE,
                    entity_id TEXT REFERENCES entities(entity_id),
                    canonical_type TEXT NOT NULL,
                    raw_label TEXT NOT NULL,
                    attrs_json TEXT NOT NULL,
                    activity TEXT NOT NULL,
                    zone TEXT NOT NULL,
                    hazard_flags_json TEXT NOT NULL,
                    confidence REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_detections_type ON detections(canonical_type);
                CREATE INDEX IF NOT EXISTS idx_detections_frame ON detections(frame_id);
                CREATE INDEX IF NOT EXISTS idx_detections_entity ON detections(entity_id);

                CREATE TABLE IF NOT EXISTS sightings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
                    frame_id INTEGER NOT NULL REFERENCES frames(frame_id) ON DELETE CASCADE,
                    ts TEXT NOT NULL,
                    ts_epoch REAL NOT NULL,
                    zone TEXT NOT NULL,
                    confidence REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_sightings_entity_ts ON sightings(entity_id, ts_epoch);

                CREATE TABLE IF NOT EXISTS visits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
                    enter_ts TEXT NOT NULL,
                    enter_epoch REAL NOT NULL,
                    exit_ts TEXT,
                    exit_epoch REAL,
                    zones_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_visits_entity ON visits(entity_id, enter_epoch);

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    frame_id INTEGER NOT NULL REFERENCES frames(frame_id) ON DELETE CASCADE,
                    ts TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    entity_id TEXT,
                    zone TEXT NOT NULL,
                    text TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);

                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    rule_id TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    zone TEXT NOT NULL,
                    ts TEXT NOT NULL,
                    ts_epoch REAL NOT NULL,
                    updated_ts TEXT NOT NULL,
                    closed_ts TEXT,
                    evidence_frame_ids_json TEXT NOT NULL,
                    explanation TEXT NOT NULL,
                    why_not_higher TEXT NOT NULL,
                    recommended_action TEXT NOT NULL,
                    drone_task TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_alerts_open ON alerts(status, rule_id, entity_id, zone);

                CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(
                    frame_id UNINDEXED,
                    zone,
                    caption,
                    canonical_types,
                    attrs_text,
                    tokenize='porter unicode61'
                );

                CREATE TABLE IF NOT EXISTS summaries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    level TEXT NOT NULL,
                    bucket_key TEXT NOT NULL,
                    start_ts TEXT NOT NULL,
                    end_ts TEXT NOT NULL,
                    text TEXT NOT NULL,
                    UNIQUE(level, bucket_key)
                );
                CREATE INDEX IF NOT EXISTS idx_summaries_level ON summaries(level, start_ts);
                """
            )

    def frame_exists(self, frame_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM frames WHERE frame_id = ?", (frame_id,)).fetchone()
            return row is not None

    def insert_frame_only(
        self,
        tick: FrameTick,
        ts_local_iso: str,
        ts_epoch: float,
        zone: str,
        provider_mode: str,
    ) -> bool:
        """Insert a frame row if new. Returns False if duplicate frame_id."""
        with self._connect() as conn:
            exists = conn.execute("SELECT 1 FROM frames WHERE frame_id = ?", (tick.frame_id,)).fetchone()
            if exists is not None:
                return False
            telemetry_json = json.dumps(tick.telemetry.to_dict()) if tick.telemetry else None
            conn.execute(
                """
                INSERT INTO frames(frame_id, ts, ts_epoch, zone, telemetry_json, caption, provider_mode)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (tick.frame_id, ts_local_iso, ts_epoch, zone, telemetry_json, tick.frame_text, provider_mode),
            )
            return True

    def insert_detection(
        self,
        frame_id: int,
        det: Detection,
        zone: str,
        entity_id: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO detections(
                    frame_id, entity_id, canonical_type, raw_label, attrs_json,
                    activity, zone, hazard_flags_json, confidence
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    frame_id,
                    entity_id,
                    det.canonical_type,
                    det.raw_label,
                    json.dumps(det.attrs, sort_keys=True),
                    det.activity,
                    zone,
                    json.dumps(list(det.hazard_flags)),
                    det.confidence,
                ),
            )

    def insert_event(self, evt: EventRecord, entity_id: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO events(frame_id, ts, kind, entity_id, zone, text)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (evt.frame_id, evt.ts, evt.kind, entity_id, evt.zone, evt.text),
            )

    def insert_frame_bundle(
        self,
        tick: FrameTick,
        ts_local_iso: str,
        ts_epoch: float,
        zone: str,
        provider_mode: str,
        detections: list[Detection],
        events: list[EventRecord],
        entity_ids: list[str | None] | None = None,
    ) -> bool:
        """Persist a frame, its detections, and its events atomically. Returns False if duplicate."""
        if not self.insert_frame_only(tick, ts_local_iso, ts_epoch, zone, provider_mode):
            return False
        ids = entity_ids if entity_ids is not None else [None] * len(detections)
        for det, eid in zip(detections, ids):
            self.insert_detection(tick.frame_id, det, det.zone_mentioned or zone, entity_id=eid)
        for evt in events:
            self.insert_event(evt)
        return True

    def upsert_entity(
        self,
        *,
        entity_id: str,
        canonical_type: str,
        attrs: dict[str, str],
        first_seen_ts: str,
        first_seen_epoch: float,
        last_seen_ts: str,
        last_seen_epoch: float,
        last_zone: str,
        state: str,
        visits_today: int,
        visit_date: str,
        maybe_same_as: str | None,
        is_familiar: bool,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO entities(
                    entity_id, canonical_type, attrs_json, first_seen_ts, first_seen_epoch,
                    last_seen_ts, last_seen_epoch, last_zone, state, visits_today,
                    visit_date, maybe_same_as, is_familiar
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(entity_id) DO UPDATE SET
                    attrs_json = excluded.attrs_json,
                    last_seen_ts = excluded.last_seen_ts,
                    last_seen_epoch = excluded.last_seen_epoch,
                    last_zone = excluded.last_zone,
                    state = excluded.state,
                    visits_today = excluded.visits_today,
                    visit_date = excluded.visit_date,
                    maybe_same_as = COALESCE(entities.maybe_same_as, excluded.maybe_same_as),
                    is_familiar = MAX(entities.is_familiar, excluded.is_familiar)
                """,
                (
                    entity_id,
                    canonical_type,
                    json.dumps(attrs, sort_keys=True),
                    first_seen_ts,
                    first_seen_epoch,
                    last_seen_ts,
                    last_seen_epoch,
                    last_zone,
                    state,
                    visits_today,
                    visit_date,
                    maybe_same_as,
                    1 if is_familiar else 0,
                ),
            )

    def insert_sighting(
        self,
        *,
        entity_id: str,
        frame_id: int,
        ts: str,
        ts_epoch: float,
        zone: str,
        confidence: float,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sightings(entity_id, frame_id, ts, ts_epoch, zone, confidence)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (entity_id, frame_id, ts, ts_epoch, zone, confidence),
            )

    def fetch_open_visit(self, entity_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM visits
                WHERE entity_id = ? AND exit_ts IS NULL
                ORDER BY enter_epoch DESC LIMIT 1
                """,
                (entity_id,),
            ).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["zones"] = json.loads(item.pop("zones_json"))
            return item

    def open_visit(self, entity_id: str, enter_ts: str, enter_epoch: float, zone: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO visits(entity_id, enter_ts, enter_epoch, exit_ts, exit_epoch, zones_json)
                VALUES (?, ?, ?, NULL, NULL, ?)
                """,
                (entity_id, enter_ts, enter_epoch, json.dumps([zone])),
            )
            return int(cur.lastrowid)

    def update_visit_zones(self, visit_id: int, zones: list[str]) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE visits SET zones_json = ? WHERE id = ?", (json.dumps(zones), visit_id))

    def close_visit(self, visit_id: int, exit_ts: str, exit_epoch: float) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE visits SET exit_ts = ?, exit_epoch = ? WHERE id = ?",
                (exit_ts, exit_epoch, visit_id),
            )

    def fetch_entities(self, canonical_type: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if canonical_type is None:
                rows = conn.execute("SELECT * FROM entities ORDER BY first_seen_epoch, entity_id").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM entities WHERE canonical_type = ? ORDER BY first_seen_epoch, entity_id",
                    (canonical_type,),
                ).fetchall()
            results: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                item["attrs"] = json.loads(item.pop("attrs_json"))
                item["is_familiar"] = bool(item["is_familiar"])
                results.append(item)
            return results

    def fetch_entity(self, entity_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,)).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["attrs"] = json.loads(item.pop("attrs_json"))
            item["is_familiar"] = bool(item["is_familiar"])
            return item

    def fetch_visits(self, entity_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if entity_id is None:
                rows = conn.execute("SELECT * FROM visits ORDER BY enter_epoch, id").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM visits WHERE entity_id = ? ORDER BY enter_epoch, id",
                    (entity_id,),
                ).fetchall()
            results: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                item["zones"] = json.loads(item.pop("zones_json"))
                results.append(item)
            return results

    def fetch_sightings(self, entity_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM sightings WHERE entity_id = ? ORDER BY ts_epoch, id",
                (entity_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def fetch_frames(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM frames ORDER BY ts_epoch, frame_id").fetchall()
            return [dict(r) for r in rows]

    def fetch_detections(self, frame_id: int | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if frame_id is None:
                rows = conn.execute("SELECT * FROM detections ORDER BY id").fetchall()
            else:
                rows = conn.execute("SELECT * FROM detections WHERE frame_id = ? ORDER BY id", (frame_id,)).fetchall()
            results: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                item["attrs"] = json.loads(item.pop("attrs_json"))
                item["hazard_flags"] = json.loads(item.pop("hazard_flags_json"))
                results.append(item)
            return results

    def fetch_events(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM events ORDER BY id").fetchall()
            return [dict(r) for r in rows]

    def lower_frame_detection_confidence(self, frame_id: int, max_conf: float = 0.5) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE detections SET confidence = MIN(confidence, ?) WHERE frame_id = ?",
                (max_conf, frame_id),
            )

    def fetch_open_alert(self, rule_id: str, entity_id: str, zone: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM alerts
                WHERE status = 'open' AND rule_id = ? AND entity_id = ? AND zone = ?
                ORDER BY id DESC LIMIT 1
                """,
                (rule_id, entity_id, zone),
            ).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["evidence_frame_ids"] = json.loads(item.pop("evidence_frame_ids_json"))
            return item

    def insert_alert(
        self,
        *,
        rule_id: str,
        severity: str,
        entity_id: str,
        zone: str,
        ts: str,
        ts_epoch: float,
        evidence_frame_ids: list[int],
        explanation: str,
        why_not_higher: str,
        recommended_action: str,
        drone_task: str = "",
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO alerts(
                    rule_id, severity, status, entity_id, zone, ts, ts_epoch,
                    updated_ts, closed_ts, evidence_frame_ids_json, explanation,
                    why_not_higher, recommended_action, drone_task
                )
                VALUES (?, ?, 'open', ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)
                """,
                (
                    rule_id,
                    severity,
                    entity_id,
                    zone,
                    ts,
                    ts_epoch,
                    ts,
                    json.dumps(evidence_frame_ids),
                    explanation,
                    why_not_higher,
                    recommended_action,
                    drone_task,
                ),
            )
            return int(cur.lastrowid)

    def update_alert(
        self,
        alert_id: int,
        *,
        severity: str,
        updated_ts: str,
        evidence_frame_ids: list[int],
        explanation: str,
        why_not_higher: str,
        recommended_action: str,
        drone_task: str = "",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE alerts
                SET severity = ?, updated_ts = ?, evidence_frame_ids_json = ?,
                    explanation = ?, why_not_higher = ?, recommended_action = ?, drone_task = ?
                WHERE id = ?
                """,
                (
                    severity,
                    updated_ts,
                    json.dumps(evidence_frame_ids),
                    explanation,
                    why_not_higher,
                    recommended_action,
                    drone_task,
                    alert_id,
                ),
            )

    def close_alert(self, alert_id: int, closed_ts: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE alerts SET status = 'closed', closed_ts = ?, updated_ts = ? WHERE id = ?",
                (closed_ts, closed_ts, alert_id),
            )

    def fetch_alerts(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status is None:
                rows = conn.execute("SELECT * FROM alerts ORDER BY ts_epoch, id").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM alerts WHERE status = ? ORDER BY ts_epoch, id",
                    (status,),
                ).fetchall()
            results: list[dict[str, Any]] = []
            for row in rows:
                item = dict(row)
                item["evidence_frame_ids"] = json.loads(item.pop("evidence_frame_ids_json"))
                results.append(item)
            return results

    def index_frame_fts(
        self,
        *,
        frame_id: int,
        zone: str,
        caption: str,
        detections: list[Detection],
        time_tags: str = "",
    ) -> None:
        canonical_types = " ".join(sorted({d.canonical_type for d in detections}))
        attrs_parts: list[str] = []
        for det in detections:
            attrs_parts.append(det.raw_label)
            attrs_parts.append(det.activity)
            attrs_parts.extend(det.attrs.values())
            attrs_parts.extend(det.hazard_flags)
        if time_tags:
            attrs_parts.append(time_tags)
        attrs_text = " ".join(attrs_parts)
        with self._connect() as conn:
            conn.execute("DELETE FROM frames_fts WHERE frame_id = ?", (frame_id,))
            conn.execute(
                """
                INSERT INTO frames_fts(frame_id, zone, caption, canonical_types, attrs_text)
                VALUES (?, ?, ?, ?, ?)
                """,
                (frame_id, zone.replace("_", " "), caption, canonical_types, attrs_text),
            )

    def max_frame_id(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COALESCE(MAX(frame_id), 0) AS max_id FROM frames").fetchone()
            return int(row["max_id"])

    def count_frames(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM frames").fetchone()
            return int(row["cnt"])

    def reset_all(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                DELETE FROM alerts;
                DELETE FROM events;
                DELETE FROM visits;
                DELETE FROM sightings;
                DELETE FROM detections;
                DELETE FROM entities;
                DELETE FROM frames;
                DELETE FROM frames_fts;
                DELETE FROM summaries;
                """
            )

    def replace_summaries(self, rows: list[tuple[str, str, str, str, str]]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM summaries")
            conn.executemany(
                """
                INSERT INTO summaries(level, bucket_key, start_ts, end_ts, text)
                VALUES (?, ?, ?, ?, ?)
                """,
                rows,
            )

    def fetch_summaries(self, level: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if level is None:
                rows = conn.execute("SELECT * FROM summaries ORDER BY level, start_ts").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM summaries WHERE level = ? ORDER BY start_ts",
                    (level,),
                ).fetchall()
            return [dict(r) for r in rows]
