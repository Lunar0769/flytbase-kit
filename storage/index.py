from __future__ import annotations

import json
import re
from typing import Any

from pipeline.perception import TYPE_SYNONYMS
from pipeline.time_utils import parse_frame_ts
from storage.db import Database

STOP_WORDS: frozenset[str] = frozenset(
    {
        "show", "me", "all", "the", "a", "an", "events", "event", "frames", "frame",
        "what", "when", "where", "which", "was", "were", "is", "are", "in", "on",
        "at", "by", "near", "for", "of", "to", "and", "or", "with", "during", "any",
        "find", "list", "get", "happened", "after",
    }
)

QUERY_SYNONYMS: dict[str, tuple[str, ...]] = {
    canonical: tuple({canonical, *[t.replace("-", "") for t in terms], *terms})
    for canonical, terms in TYPE_SYNONYMS.items()
}


class FrameIndex:
    """Queryable frame-by-frame index backed by SQLite + FTS5."""

    def __init__(self, db: Database, property_tz: str = "Asia/Kolkata") -> None:
        self.db = db
        self.property_tz = property_tz

    def _hydrate_frames(self, frame_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not frame_rows:
            return []
        frame_ids = [int(r["frame_id"]) for r in frame_rows]
        placeholders = ",".join("?" for _ in frame_ids)
        with self.db._connect() as conn:
            det_rows = conn.execute(
                f"SELECT * FROM detections WHERE frame_id IN ({placeholders}) ORDER BY id",
                frame_ids,
            ).fetchall()
        dets_by_frame: dict[int, list[dict[str, Any]]] = {fid: [] for fid in frame_ids}
        for row in det_rows:
            d = dict(row)
            d["attrs"] = json.loads(d.pop("attrs_json"))
            d["hazard_flags"] = json.loads(d.pop("hazard_flags_json"))
            dets_by_frame[int(d["frame_id"])].append(d)

        results: list[dict[str, Any]] = []
        for row in frame_rows:
            item = dict(row)
            tel_raw = item.pop("telemetry_json")
            item["telemetry"] = json.loads(tel_raw) if tel_raw else None
            item["detections"] = dets_by_frame.get(int(item["frame_id"]), [])
            results.append(item)
        return results

    def by_time(self, start: str, end: str, zone: str | None = None) -> list[dict[str, Any]]:
        start_epoch = parse_frame_ts(start, self.property_tz).timestamp()
        end_epoch = parse_frame_ts(end, self.property_tz).timestamp()
        with self.db._connect() as conn:
            if zone:
                rows = conn.execute(
                    """
                    SELECT * FROM frames
                    WHERE ts_epoch >= ? AND ts_epoch <= ? AND zone = ?
                    ORDER BY ts_epoch, frame_id
                    """,
                    (start_epoch, end_epoch, zone),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM frames
                    WHERE ts_epoch >= ? AND ts_epoch <= ?
                    ORDER BY ts_epoch, frame_id
                    """,
                    (start_epoch, end_epoch),
                ).fetchall()
        return self._hydrate_frames([dict(r) for r in rows])

    def by_object(
        self,
        *,
        canonical_type: str | None = None,
        attrs: dict[str, str] | None = None,
        entity_id: str | None = None,
        time_range: tuple[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if canonical_type:
            clauses.append("d.canonical_type = ?")
            params.append(canonical_type.lower())
        if entity_id:
            clauses.append("d.entity_id = ?")
            params.append(entity_id)
        if time_range:
            s_ep = parse_frame_ts(time_range[0], self.property_tz).timestamp()
            e_ep = parse_frame_ts(time_range[1], self.property_tz).timestamp()
            clauses.append("f.ts_epoch >= ? AND f.ts_epoch <= ?")
            params.extend([s_ep, e_ep])

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT DISTINCT f.*
            FROM frames f
            JOIN detections d ON d.frame_id = f.frame_id
            {where}
            ORDER BY f.ts_epoch, f.frame_id
        """
        with self.db._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        hydrated = self._hydrate_frames([dict(r) for r in rows])
        if not attrs:
            return hydrated
        filtered: list[dict[str, Any]] = []
        for frame in hydrated:
            for det in frame["detections"]:
                if canonical_type and det["canonical_type"] != canonical_type.lower():
                    continue
                if all(det["attrs"].get(k) == v for k, v in attrs.items()):
                    filtered.append(frame)
                    break
        return filtered

    def timeline(self, entity_id: str) -> dict[str, Any]:
        entity = self.db.fetch_entity(entity_id)
        sightings = self.db.fetch_sightings(entity_id)
        visits = self.db.fetch_visits(entity_id=entity_id)
        with self.db._connect() as conn:
            evt_rows = conn.execute(
                "SELECT * FROM events WHERE entity_id = ? ORDER BY id",
                (entity_id,),
            ).fetchall()
            alert_rows = conn.execute(
                "SELECT * FROM alerts WHERE entity_id = ? ORDER BY ts_epoch, id",
                (entity_id,),
            ).fetchall()
        alerts: list[dict[str, Any]] = []
        for r in alert_rows:
            item = dict(r)
            item["evidence_frame_ids"] = json.loads(item.pop("evidence_frame_ids_json"))
            alerts.append(item)
        return {
            "entity": entity,
            "sightings": sightings,
            "visits": visits,
            "events": [dict(r) for r in evt_rows],
            "alerts": alerts,
        }

    def _tokenize_query(self, text: str) -> list[str]:
        raw_tokens = re.findall(r"[a-zA-Z0-9]+", text.lower())
        cleaned = [t for t in raw_tokens if t not in STOP_WORDS]
        return cleaned if cleaned else raw_tokens

    def _fts_query_ids(self, match_expr: str, k: int, columns_prefix: str = "") -> list[int]:
        if not match_expr:
            return []
        query = f"{columns_prefix}{match_expr}" if columns_prefix else match_expr
        with self.db._connect() as conn:
            rows = conn.execute(
                """
                SELECT frame_id, bm25(frames_fts) AS rank
                FROM frames_fts
                WHERE frames_fts MATCH ?
                ORDER BY rank
                LIMIT ?
                """,
                (query, k),
            ).fetchall()
        return [int(r["frame_id"]) for r in rows]

    def search(self, text: str, k: int = 20, mode: str = "expanded") -> list[dict[str, Any]]:
        tokens = self._tokenize_query(text)
        if not tokens:
            return []

        if mode == "fts_raw":
            expr = " OR ".join(tokens)
            ids = self._fts_query_ids(expr, k, columns_prefix="caption : ")
            return self._fetch_frames_by_ids(ids)

        # Expanded FTS5 across all indexed columns + ontology synonyms
        expanded_terms: list[str] = []
        matched_types: list[str] = []
        for tok in tokens:
            group: list[str] = [tok]
            for canonical, syns in QUERY_SYNONYMS.items():
                if tok == canonical or tok in syns:
                    matched_types.append(canonical)
                    group.extend(s for s in syns if s.isalnum())
            deduped = list(dict.fromkeys(group))
            expanded_terms.append(f"({' OR '.join(deduped)})" if len(deduped) > 1 else deduped[0])

        fts_expr = " AND ".join(expanded_terms)
        fts_ids = self._fts_query_ids(fts_expr, k)
        if not fts_ids and len(expanded_terms) > 1:
            fts_ids = self._fts_query_ids(" OR ".join(expanded_terms), k)

        if mode == "expanded":
            return self._fetch_frames_by_ids(fts_ids[:k])

        # Hybrid: Reciprocal Rank Fusion over expanded FTS5 + structured type lookup
        scores: dict[int, float] = {}
        for rank, fid in enumerate(fts_ids):
            scores[fid] = scores.get(fid, 0.0) + 1.0 / (60.0 + rank)
        for canonical in dict.fromkeys(matched_types):
            struct_hits = self.by_object(canonical_type=canonical)
            for rank, frame in enumerate(struct_hits):
                fid = int(frame["frame_id"])
                scores[fid] = scores.get(fid, 0.0) + 1.0 / (60.0 + rank)

        ranked_ids = [fid for fid, _ in sorted(scores.items(), key=lambda item: -item[1])][:k]
        return self._fetch_frames_by_ids(ranked_ids)

    def _fetch_frames_by_ids(self, frame_ids: list[int]) -> list[dict[str, Any]]:
        if not frame_ids:
            return []
        placeholders = ",".join("?" for _ in frame_ids)
        with self.db._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM frames WHERE frame_id IN ({placeholders})",
                frame_ids,
            ).fetchall()
        row_map = {int(r["frame_id"]): dict(r) for r in rows}
        ordered = [row_map[fid] for fid in frame_ids if fid in row_map]
        return self._hydrate_frames(ordered)

    def stats(self) -> dict[str, Any]:
        with self.db._connect() as conn:
            frames_cnt = int(conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0])
            entities_cnt = int(conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0])
            events_cnt = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
            open_alerts = int(conn.execute("SELECT COUNT(*) FROM alerts WHERE status = 'open'").fetchone()[0])
            closed_alerts = int(conn.execute("SELECT COUNT(*) FROM alerts WHERE status = 'closed'").fetchone()[0])
            det_rows = conn.execute(
                "SELECT canonical_type, COUNT(*) AS cnt FROM detections GROUP BY canonical_type"
            ).fetchall()
        return {
            "frames": frames_cnt,
            "entities": entities_cnt,
            "events": events_cnt,
            "open_alerts": open_alerts,
            "closed_alerts": closed_alerts,
            "detections_by_type": {str(r["canonical_type"]): int(r["cnt"]) for r in det_rows},
        }
