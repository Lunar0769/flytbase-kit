from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Telemetry:
    """Drone telemetry attached to a frame tick."""

    zone: str
    x: float
    y: float
    alt_m: float
    battery_pct: float
    gps_ok: bool
    docked: bool

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> Telemetry | None:
        if raw is None:
            return None
        return cls(
            zone=str(raw.get("zone", "unknown")),
            x=float(raw.get("x", 0.0)),
            y=float(raw.get("y", 0.0)),
            alt_m=float(raw.get("alt_m", 0.0)),
            battery_pct=float(raw.get("battery_pct", 0.0)),
            gps_ok=bool(raw.get("gps_ok", False)),
            docked=bool(raw.get("docked", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FrameTick:
    """Single timestamped telemetry + frame description tick."""

    frame_id: int
    ts: str
    telemetry: Telemetry | None
    frame_text: str

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> FrameTick:
        return cls(
            frame_id=int(raw["frame_id"]),
            ts=str(raw["ts"]),
            telemetry=Telemetry.from_dict(raw.get("telemetry")),
            frame_text=str(raw.get("frame_text", "")),
        )


@dataclass(frozen=True)
class Detection:
    """Structured object/activity observation extracted from a frame."""

    canonical_type: str
    raw_label: str
    attrs: dict[str, str] = field(default_factory=dict)
    activity: str = "spotted"
    zone_mentioned: str | None = None
    hazard_flags: tuple[str, ...] = ()
    confidence: float = 0.85

    def to_dict(self) -> dict[str, Any]:
        return {
            "canonical_type": self.canonical_type,
            "raw_label": self.raw_label,
            "attrs": dict(self.attrs),
            "activity": self.activity,
            "zone_mentioned": self.zone_mentioned,
            "hazard_flags": list(self.hazard_flags),
            "confidence": self.confidence,
        }


@dataclass(frozen=True)
class PerceptionResult:
    """Perception output including provider mode for observability."""

    detections: list[Detection]
    provider_mode: str  # "gemini" or "deterministic_fallback"


@dataclass(frozen=True)
class EventRecord:
    """Human-readable log event stored in SQLite."""

    frame_id: int
    ts: str
    kind: str
    zone: str
    text: str
