from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pipeline.models import Detection
from pipeline.time_utils import parse_frame_ts
from storage.db import Database

STRONG_CONFLICT_KEYS: tuple[str, ...] = ("plate", "color", "make", "model", "clothing")
ATTR_WEIGHTS: dict[str, float] = {
    "plate": 0.50,
    "model": 0.30,
    "make": 0.20,
    "color": 0.28,
    "clothing": 0.30,
}

ADJACENT_ZONES: dict[str, set[str]] = {
    "main_gate": {"main_gate", "garage", "north_fence"},
    "garage": {"garage", "main_gate", "loading_dock", "dock"},
    "loading_dock": {"loading_dock", "garage", "north_fence"},
    "north_fence": {"north_fence", "main_gate", "loading_dock"},
    "dock": {"dock", "garage"},
}


@dataclass(frozen=True)
class MemoryConfig:
    """Configurable thresholds for entity matching and visit segmentation."""

    merge_threshold: float = 0.55
    split_threshold: float = 0.35
    visit_gap_s: float = 900.0
    recency_half_life_s: float = 1800.0


@dataclass(frozen=True)
class MatchOutcome:
    """Result of resolving a detection against entity memory."""

    entity_id: str
    is_new_entity: bool
    is_new_visit: bool
    visits_today: int
    maybe_same_as: str | None


def load_allowlisted_vehicles(property_path: Path | None = None) -> list[dict[str, str]]:
    path = property_path or (Path(__file__).resolve().parent.parent / "data" / "property.json")
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return [dict(item) for item in data.get("allowlisted_vehicles", [])]


class EntityMemory:
    """Persistent SQLite-backed entity re-identification, visit segmentation, and dwell tracker."""

    def __init__(
        self,
        db: Database,
        property_tz: str = "Asia/Kolkata",
        config: MemoryConfig | None = None,
        allowlist: list[dict[str, str]] | None = None,
    ) -> None:
        self.db = db
        self.property_tz = property_tz
        self.config = config or MemoryConfig()
        self.allowlist = allowlist if allowlist is not None else load_allowlisted_vehicles()

    def _is_allowlisted(self, canonical_type: str, attrs: dict[str, str]) -> bool:
        for item in self.allowlist:
            if item.get("type") != canonical_type:
                continue
            keys = [k for k in ("color", "make", "model", "plate") if item.get(k)]
            if keys and all(attrs.get(k) == item[k] for k in keys):
                return True
        return False

    def _score_candidate(
        self,
        det: Detection,
        zone: str,
        ts_epoch: float,
        candidate: dict[str, Any],
        excluded_ids: set[str],
    ) -> float | None:
        """Return similarity score in [0, 1], or None when hard gates block merging."""
        eid = candidate["entity_id"]
        if eid in excluded_ids:
            return None
        if candidate["canonical_type"] != det.canonical_type:
            return None

        cand_attrs = candidate["attrs"]
        for key in STRONG_CONFLICT_KEYS:
            v_new = det.attrs.get(key)
            v_old = cand_attrs.get(key)
            if v_new and v_old and v_new != v_old:
                return None

        dt_s = max(0.0, ts_epoch - float(candidate["last_seen_epoch"]))
        last_zone = str(candidate["last_zone"])
        if dt_s <= 30.0 and zone not in ADJACENT_ZONES.get(last_zone, {last_zone}):
            return None

        score = 0.15  # same canonical type baseline
        for key, weight in ATTR_WEIGHTS.items():
            v_new = det.attrs.get(key)
            v_old = cand_attrs.get(key)
            if v_new and v_old and v_new == v_old:
                score += weight

        recency_bonus = 0.15 * math.exp(-dt_s / self.config.recency_half_life_s)
        score += recency_bonus

        if zone == last_zone:
            score += 0.15
        elif zone in ADJACENT_ZONES.get(last_zone, set()):
            score += 0.07

        return min(1.0, score)

    def _next_entity_id(self, canonical_type: str) -> str:
        existing = self.db.fetch_entities(canonical_type=canonical_type)
        return f"{canonical_type}_{len(existing) + 1:03d}"

    def assign_and_record(
        self,
        det: Detection,
        frame_id: int,
        ts_local_iso: str,
        ts_epoch: float,
        zone: str,
        same_frame_entities: set[str],
    ) -> MatchOutcome:
        """Match detection to an existing entity or create one, then update sightings/visits."""
        candidates = self.db.fetch_entities(canonical_type=det.canonical_type)
        best_candidate: dict[str, Any] | None = None
        best_score = -1.0

        for cand in candidates:
            score = self._score_candidate(det, zone, ts_epoch, cand, same_frame_entities)
            if score is not None and score > best_score:
                best_score = score
                best_candidate = cand

        local_date = ts_local_iso[:10]

        if best_candidate is not None and best_score >= self.config.merge_threshold:
            eid = str(best_candidate["entity_id"])
            merged_attrs = dict(best_candidate["attrs"])
            merged_attrs.update(det.attrs)
            familiar = bool(best_candidate["is_familiar"]) or (
                best_candidate["visit_date"] != local_date and (ts_epoch - float(best_candidate["last_seen_epoch"])) > self.config.visit_gap_s
            ) or self._is_allowlisted(det.canonical_type, merged_attrs)

            open_visit = self.db.fetch_open_visit(eid)
            gap_s = ts_epoch - float(best_candidate["last_seen_epoch"])
            if open_visit is None or gap_s > self.config.visit_gap_s:
                if open_visit is not None:
                    self.db.close_visit(
                        open_visit["id"],
                        str(best_candidate["last_seen_ts"]),
                        float(best_candidate["last_seen_epoch"]),
                    )
                self.db.open_visit(eid, ts_local_iso, ts_epoch, zone)
                visits_today = (int(best_candidate["visits_today"]) + 1) if best_candidate["visit_date"] == local_date else 1
                is_new_visit = True
            else:
                zones = list(open_visit["zones"])
                if zone not in zones:
                    zones.append(zone)
                    self.db.update_visit_zones(open_visit["id"], zones)
                visits_today = int(best_candidate["visits_today"])
                is_new_visit = False

            self.db.upsert_entity(
                entity_id=eid,
                canonical_type=det.canonical_type,
                attrs=merged_attrs,
                first_seen_ts=str(best_candidate["first_seen_ts"]),
                first_seen_epoch=float(best_candidate["first_seen_epoch"]),
                last_seen_ts=ts_local_iso,
                last_seen_epoch=ts_epoch,
                last_zone=zone,
                state="present",
                visits_today=visits_today,
                visit_date=local_date,
                maybe_same_as=best_candidate["maybe_same_as"],
                is_familiar=familiar,
            )
            self.db.insert_sighting(
                entity_id=eid,
                frame_id=frame_id,
                ts=ts_local_iso,
                ts_epoch=ts_epoch,
                zone=zone,
                confidence=det.confidence,
            )
            return MatchOutcome(
                entity_id=eid,
                is_new_entity=False,
                is_new_visit=is_new_visit,
                visits_today=visits_today,
                maybe_same_as=best_candidate["maybe_same_as"],
            )

        # Conservative split (with maybe_same_as flagged in intermediate band)
        maybe_same_as: str | None = None
        if best_candidate is not None and best_score >= self.config.split_threshold:
            maybe_same_as = str(best_candidate["entity_id"])

        eid = self._next_entity_id(det.canonical_type)
        familiar = self._is_allowlisted(det.canonical_type, det.attrs)
        self.db.upsert_entity(
            entity_id=eid,
            canonical_type=det.canonical_type,
            attrs=det.attrs,
            first_seen_ts=ts_local_iso,
            first_seen_epoch=ts_epoch,
            last_seen_ts=ts_local_iso,
            last_seen_epoch=ts_epoch,
            last_zone=zone,
            state="present",
            visits_today=1,
            visit_date=local_date,
            maybe_same_as=maybe_same_as,
            is_familiar=familiar,
        )
        self.db.open_visit(eid, ts_local_iso, ts_epoch, zone)
        self.db.insert_sighting(
            entity_id=eid,
            frame_id=frame_id,
            ts=ts_local_iso,
            ts_epoch=ts_epoch,
            zone=zone,
            confidence=det.confidence,
        )
        return MatchOutcome(
            entity_id=eid,
            is_new_entity=True,
            is_new_visit=True,
            visits_today=1,
            maybe_same_as=maybe_same_as,
        )

    def dwell_seconds(self, entity_id: str, zone: str) -> float:
        """Continuous dwell duration (seconds) in the current zone for the latest visit."""
        sightings = self._contiguous_zone_sightings(entity_id, zone)
        if not sightings:
            return 0.0
        return max(0.0, float(sightings[-1]["ts_epoch"]) - float(sightings[0]["ts_epoch"]))

    def dwell_frame_ids(self, entity_id: str, zone: str) -> list[int]:
        """Frame IDs belonging to the entity's current contiguous dwell in zone."""
        return [int(row["frame_id"]) for row in self._contiguous_zone_sightings(entity_id, zone)]

    def _contiguous_zone_sightings(self, entity_id: str, zone: str) -> list[dict[str, Any]]:
        sightings = self.db.fetch_sightings(entity_id)
        if not sightings or sightings[-1]["zone"] != zone:
            return []
        contiguous: list[dict[str, Any]] = [sightings[-1]]
        prev_epoch = float(sightings[-1]["ts_epoch"])
        for row in reversed(sightings[:-1]):
            if row["zone"] != zone:
                break
            row_epoch = float(row["ts_epoch"])
            if (prev_epoch - row_epoch) > self.config.visit_gap_s:
                break
            contiguous.append(row)
            prev_epoch = row_epoch
        contiguous.reverse()
        return contiguous

    def visits_today(self, entity_id: str, ref_ts: str | None = None) -> int:
        entity = self.db.fetch_entity(entity_id)
        if entity is None:
            return 0
        if ref_ts is not None:
            ref_date = parse_frame_ts(ref_ts, self.property_tz).date().isoformat()
            if entity["visit_date"] != ref_date:
                return 0
        return int(entity["visits_today"])

    def first_seen_today(self, entity_id: str) -> str | None:
        entity = self.db.fetch_entity(entity_id)
        return str(entity["first_seen_ts"]) if entity else None

    def is_familiar(self, entity_id: str) -> bool:
        entity = self.db.fetch_entity(entity_id)
        return bool(entity["is_familiar"]) if entity else False

    def last_zone(self, entity_id: str) -> str | None:
        entity = self.db.fetch_entity(entity_id)
        return str(entity["last_zone"]) if entity else None
