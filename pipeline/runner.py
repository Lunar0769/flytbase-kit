from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from pipeline.ingest import TimeOrderBuffer
from pipeline.memory import EntityMemory
from pipeline.models import Detection, EventRecord, FrameTick
from pipeline.perception import PerceptionProvider
from pipeline.time_utils import format_hhmm, parse_frame_ts
from storage.db import Database

if TYPE_CHECKING:
    from pipeline.rules import RulesEngine


def _time_tags(local_dt: datetime) -> str:
    tags: list[str] = [format_hhmm(local_dt)]
    h, m = local_dt.hour, local_dt.minute
    if (h == 23 and m >= 55) or h == 0:
        tags.extend(["midnight", "night"])
    elif h < 6 or h >= 19:
        tags.append("night")
    elif 6 <= h < 12:
        tags.append("morning")
    elif h == 12:
        tags.append("noon")
    elif 13 <= h < 17:
        tags.append("afternoon")
    else:
        tags.append("evening")
    return " ".join(tags)


def _describe_subject(det: Detection) -> str:
    parts: list[str] = []
    if det.attrs.get("color"):
        parts.append(det.attrs["color"].capitalize())
    if det.attrs.get("make"):
        parts.append(det.attrs["make"])
    if det.attrs.get("model"):
        parts.append(det.attrs["model"])
    if not parts:
        parts.append(det.canonical_type.capitalize())
    elif det.canonical_type == "person":
        parts.append("person")
    if det.attrs.get("clothing"):
        parts.append(f"in {det.attrs['clothing']}")
    if det.attrs.get("plate"):
        parts.append(f"({det.attrs['plate']})")
    return " ".join(parts)


def format_event_text(det: Detection, local_dt: datetime, zone: str) -> str:
    """Render a concise human-readable event log line from structured fields."""
    subject = _describe_subject(det)
    verb = det.activity if det.activity else "spotted"
    return f"{subject} {verb} at {zone}, {format_hhmm(local_dt)}."


def process_ticks(
    ticks: list[FrameTick],
    db: Database,
    perception: PerceptionProvider,
    property_tz: str = "Asia/Kolkata",
    memory: EntityMemory | None = None,
    rules: RulesEngine | None = None,
) -> int:
    """Sort ticks by frame timestamp, perceive, update memory, evaluate rules, and persist."""
    ordered = TimeOrderBuffer(property_tz=property_tz).sort_and_dedupe(ticks)
    active_memory = memory or EntityMemory(db=db, property_tz=property_tz)
    if rules is None:
        from pipeline.rules import RulesEngine

        active_rules = RulesEngine(db=db)
    else:
        active_rules = rules

    processed = 0
    for tick in ordered:
        if db.frame_exists(tick.frame_id):
            continue
        local_dt = parse_frame_ts(tick.ts, property_tz=property_tz)
        local_iso = local_dt.isoformat()
        ts_epoch = local_dt.timestamp()
        telemetry_zone = tick.telemetry.zone if tick.telemetry else "unknown"
        result = perception.extract(tick)

        if not db.insert_frame_only(tick, local_iso, ts_epoch, telemetry_zone, result.provider_mode):
            continue

        same_frame_entities: set[str] = set()
        detections_with_entities: list[tuple[Detection, str, bool, int]] = []
        for det in result.detections:
            det_zone = det.zone_mentioned or telemetry_zone
            outcome = active_memory.assign_and_record(
                det=det,
                frame_id=tick.frame_id,
                ts_local_iso=local_iso,
                ts_epoch=ts_epoch,
                zone=det_zone,
                same_frame_entities=same_frame_entities,
            )
            same_frame_entities.add(outcome.entity_id)
            detections_with_entities.append((det, outcome.entity_id, outcome.is_new_visit, outcome.visits_today))

            db.insert_detection(tick.frame_id, det, det_zone, entity_id=outcome.entity_id)
            db.insert_event(
                EventRecord(
                    frame_id=tick.frame_id,
                    ts=local_iso,
                    kind=f"detection:{det.canonical_type}",
                    zone=det_zone,
                    text=format_event_text(det, local_dt, det_zone),
                ),
                entity_id=outcome.entity_id,
            )
            if outcome.is_new_visit and outcome.visits_today >= 2:
                visit_note = (
                    f"{_describe_subject(det)} re-entered at {det_zone}, "
                    f"{format_hhmm(local_dt)} (visit #{outcome.visits_today} today)."
                )
                db.insert_event(
                    EventRecord(
                        frame_id=tick.frame_id,
                        ts=local_iso,
                        kind="memory:repeat_visit",
                        zone=det_zone,
                        text=visit_note,
                    ),
                    entity_id=outcome.entity_id,
                )

        active_rules.evaluate_frame(
            tick=tick,
            local_dt=local_dt,
            telemetry_zone=telemetry_zone,
            detections_with_entities=detections_with_entities,
            memory=active_memory,
        )
        db.index_frame_fts(
            frame_id=tick.frame_id,
            zone=telemetry_zone,
            caption=tick.frame_text,
            detections=result.detections,
            time_tags=_time_tags(local_dt),
        )
        processed += 1
    return processed
