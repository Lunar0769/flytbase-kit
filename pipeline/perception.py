from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from abc import ABC, abstractmethod

from pipeline.models import Detection, FrameTick, PerceptionResult

TYPE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "truck": ("pickup truck", "pickup", "f-150", "f150", "ranger", "lorry", "truck", "flatbed", "hilux"),
    "van": ("cargo van", "sprinter", "minivan", "van"),
    "car": ("sedan", "suv", "hatchback", "civic", "corolla", "car"),
    "person": ("person", "individual", "worker", "driver", "guard", "intruder", "suspect", "man", "woman", "figure", "someone"),
}

COLOR_MAP: dict[str, str] = {
    "reddish": "red",
    "red": "red",
    "dark blue": "blue",
    "navy": "blue",
    "blue": "blue",
    "white": "white",
    "silver": "silver",
    "grey": "grey",
    "gray": "grey",
    "black": "black",
    "dark": "dark",
    "green": "green",
    "yellow": "yellow",
}

MAKE_MAP: dict[str, str] = {
    "ford": "Ford",
    "honda": "Honda",
    "toyota": "Toyota",
    "mercedes": "Mercedes",
}

MODEL_MAP: dict[str, str] = {
    "f-150": "F150",
    "f150": "F150",
    "ranger": "Ranger",
    "civic": "Civic",
    "sprinter": "Sprinter",
    "transit": "Transit",
    "hilux": "Hilux",
}

CLOTHING_PHRASES: tuple[str, ...] = (
    "delivery uniform",
    "high-vis vest",
    "hi-vis vest",
    "dark hoodie",
    "hoodie",
    "uniform",
    "jacket",
)

ACTIVITIES: tuple[str, ...] = (
    "loitering",
    "dwelling",
    "standing",
    "idling",
    "parked",
    "reversing",
    "walking",
    "entering",
    "leaving",
    "exiting",
    "crouching",
    "pacing",
)

ZONE_ALIASES: dict[str, tuple[str, ...]] = {
    "main_gate": ("main gate", "main_gate", "front gate"),
    "loading_dock": ("loading dock", "loading_dock"),
    "north_fence": ("north fence", "north_fence", "perimeter fence"),
    "garage": ("garage", "vehicle bay", "service bay"),
    "dock": ("drone dock", "charging pad", "dock"),
}

HAZARD_PATTERNS: dict[str, tuple[str, ...]] = {
    "fire": ("fire", "flames", "burning"),
    "smoke": ("smoke", "smoldering"),
    "person_down": ("collapsed", "person down", "lying motionless", "unconscious"),
    "forced_gate": ("forced open", "broken lock", "pried open", "forced gate"),
}


def _match_word(text_lower: str, term: str) -> bool:
    return re.search(rf"\b{re.escape(term)}\b", text_lower) is not None


def _extract_zone(text_lower: str) -> str | None:
    for zone_id, aliases in ZONE_ALIASES.items():
        for alias in aliases:
            if _match_word(text_lower, alias):
                return zone_id
    return None


def _extract_hazards(text_lower: str) -> tuple[str, ...]:
    found: list[str] = []
    for flag, terms in HAZARD_PATTERNS.items():
        if any(_match_word(text_lower, term) for term in terms):
            found.append(flag)
    return tuple(found)


class PerceptionProvider(ABC):
    """Interface for turning a frame tick into structured detections."""

    @abstractmethod
    def extract(self, tick: FrameTick) -> PerceptionResult:
        raise NotImplementedError


class DeterministicPerceptionProvider(PerceptionProvider):
    """Rule- and ontology-based parser requiring zero external API calls."""

    def extract(self, tick: FrameTick) -> PerceptionResult:
        text = tick.frame_text.strip()
        if not text:
            return PerceptionResult(detections=[], provider_mode="deterministic_fallback")

        whole_zone = _extract_zone(text.lower())
        clauses = [c.strip() for c in re.split(r"[;.]|,\s+(?:and\s+)?", text) if c.strip()]
        detections: list[Detection] = []

        for clause in clauses:
            det = self._parse_clause(clause, fallback_zone=whole_zone)
            if det is not None:
                detections.append(det)

        if not detections:
            hazards = _extract_hazards(text.lower())
            if hazards:
                detections.append(
                    Detection(
                        canonical_type="hazard",
                        raw_label=hazards[0],
                        attrs={},
                        activity=hazards[0],
                        zone_mentioned=whole_zone,
                        hazard_flags=hazards,
                        confidence=0.8,
                    )
                )

        return PerceptionResult(detections=detections, provider_mode="deterministic_fallback")

    def _parse_clause(self, clause: str, fallback_zone: str | None) -> Detection | None:
        lower = clause.lower()
        hazards = _extract_hazards(lower)
        if not hazards and re.search(r"\b(now clear|area clear|sector clear|no motion|no anomalies|departed)\b", lower):
            return None

        canonical_type: str | None = None
        raw_label = ""

        for obj_type, synonyms in TYPE_SYNONYMS.items():
            for term in synonyms:
                if _match_word(lower, term):
                    canonical_type = obj_type
                    raw_label = term
                    break
            if canonical_type:
                break

        if canonical_type is None:
            if hazards:
                canonical_type = "hazard"
                raw_label = hazards[0]
            else:
                return None

        attrs: dict[str, str] = {}
        for term, norm_color in COLOR_MAP.items():
            if _match_word(lower, term) and not (term == "dark" and "dark hoodie" in lower):
                attrs["color"] = norm_color
                break

        if canonical_type in {"truck", "van", "car"}:
            for term, make in MAKE_MAP.items():
                if _match_word(lower, term):
                    attrs["make"] = make
                    break
            for term, model in MODEL_MAP.items():
                if _match_word(lower, term):
                    attrs["model"] = model
                    break
            plate_match = re.search(
                r"\b(?:plate\s+([A-Z0-9-]{4,10})|([A-Z]{2,3}-\d{3,4}))\b",
                clause,
            )
            if plate_match:
                raw_plate = (plate_match.group(1) or plate_match.group(2)).upper()
                if raw_plate != "F-150":
                    attrs["plate"] = raw_plate

        if canonical_type == "person":
            for clothing in CLOTHING_PHRASES:
                if _match_word(lower, clothing):
                    attrs["clothing"] = clothing
                    break

        activity = "spotted"
        for act in ACTIVITIES:
            if _match_word(lower, act):
                activity = act
                break
        if hazards and activity == "spotted":
            activity = hazards[0]

        zone = _extract_zone(lower) or fallback_zone
        confidence = 0.9 if attrs or hazards else 0.78
        return Detection(
            canonical_type=canonical_type,
            raw_label=raw_label,
            attrs=attrs,
            activity=activity,
            zone_mentioned=zone,
            hazard_flags=hazards,
            confidence=confidence,
        )


class GeminiPerceptionProvider(PerceptionProvider):
    """Optional Gemini structured extractor with automatic deterministic fallback."""

    def __init__(self, api_key: str | None = None, model: str | None = None, timeout_s: float = 15.0) -> None:
        self.api_key = os.environ.get("GEMINI_API_KEY", "").strip() if api_key is None else api_key.strip()
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
        self.timeout_s = timeout_s
        self.fallback = DeterministicPerceptionProvider()

    @property
    def is_live_configured(self) -> bool:
        return bool(self.api_key)

    def extract(self, tick: FrameTick) -> PerceptionResult:
        if not self.api_key or not tick.frame_text.strip():
            return self.fallback.extract(tick)

        try:
            detections = self._call_gemini(tick)
            return PerceptionResult(detections=detections, provider_mode="gemini")
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError):
            return self.fallback.extract(tick)

    def _call_gemini(self, tick: FrameTick) -> list[Detection]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}"
            f":generateContent?key={self.api_key}"
        )
        prompt = (
            "Extract security detections from this drone frame text as JSON array only. "
            "Each item keys: canonical_type (truck|van|car|person|hazard), raw_label, "
            "attrs (dict of color, make, model, plate, clothing), activity, zone_mentioned, "
            "hazard_flags (list), confidence (0-1). "
            f"Frame text: {tick.frame_text}"
        )
        body = json.dumps(
            {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
            }
        ).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        text_out = payload["candidates"][0]["content"]["parts"][0]["text"]
        items = json.loads(text_out)
        if not isinstance(items, list):
            raise ValueError("Expected JSON list from Gemini")
        detections: list[Detection] = []
        for item in items:
            detections.append(
                Detection(
                    canonical_type=str(item.get("canonical_type", "unknown")).lower(),
                    raw_label=str(item.get("raw_label", "object")),
                    attrs={str(k): str(v) for k, v in dict(item.get("attrs") or {}).items()},
                    activity=str(item.get("activity", "spotted")),
                    zone_mentioned=item.get("zone_mentioned"),
                    hazard_flags=tuple(str(x) for x in (item.get("hazard_flags") or [])),
                    confidence=float(item.get("confidence", 0.85)),
                )
            )
        return detections
