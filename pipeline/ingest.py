from __future__ import annotations

import json
from pathlib import Path

from pipeline.models import FrameTick
from pipeline.time_utils import parse_frame_ts


def load_scenario_jsonl(path: Path) -> list[FrameTick]:
    """Load pipeline input ticks from a .jsonl scenario file."""
    ticks: list[FrameTick] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_no, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in {path} line {line_no}") from exc
            ticks.append(FrameTick.from_dict(payload))
    return ticks


class TimeOrderBuffer:
    """Sorts out-of-order frame ticks chronologically and drops duplicate frame_ids."""

    def __init__(self, property_tz: str = "Asia/Kolkata") -> None:
        self.property_tz = property_tz

    def sort_and_dedupe(self, ticks: list[FrameTick]) -> list[FrameTick]:
        seen_ids: set[int] = set()
        unique: list[tuple[float, int, FrameTick]] = []
        for tick in ticks:
            if tick.frame_id in seen_ids:
                continue
            seen_ids.add(tick.frame_id)
            dt = parse_frame_ts(tick.ts, self.property_tz)
            unique.append((dt.timestamp(), tick.frame_id, tick))
        unique.sort(key=lambda item: (item[0], item[1]))
        return [item[2] for item in unique]
