from __future__ import annotations

import base64
import binascii
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

from pipeline.models import Detection, FrameTick, PerceptionResult, Telemetry
from pipeline.perception import DeterministicPerceptionProvider, PerceptionProvider


@dataclass(frozen=True)
class VisionAnalysis:
    """Caption and structured detections extracted from an image frame."""

    caption: str
    result: PerceptionResult
    error_reason: str = ""


class PrecomputedPerceptionProvider(PerceptionProvider):
    """Wraps precomputed vision detections so process_ticks runs unmodified."""

    def __init__(self, result: PerceptionResult) -> None:
        self._result = result

    def extract(self, tick: FrameTick) -> PerceptionResult:
        return self._result


class VisionPerceptionProvider:
    """Gemini Vision image-to-Detection extractor with deterministic fallback."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        self.api_key = os.environ.get("GEMINI_API_KEY", "").strip() if api_key is None else api_key.strip()
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
        self.timeout_s = timeout_s
        self.text_fallback = DeterministicPerceptionProvider()

    @property
    def is_live_configured(self) -> bool:
        return bool(self.api_key)

    def analyze_image(
        self,
        *,
        image_b64: str,
        mime_type: str,
        ts: str,
        zone: str,
        hint_text: str = "",
    ) -> VisionAnalysis:
        try:
            raw_bytes = base64.b64decode(image_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError("Invalid base64 image payload.") from exc
        if not raw_bytes:
            raise ValueError("Empty image payload.")

        error_reason = ""
        if self.api_key:
            models_to_try = list(
                dict.fromkeys([self.model, "gemini-3.1-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest"])
            )
            clean_b64 = base64.b64encode(raw_bytes).decode("ascii")
            for candidate_model in models_to_try:
                try:
                    caption, detections = self._call_gemini_vision(
                        model=candidate_model,
                        image_b64=clean_b64,
                        mime_type=mime_type,
                        zone=zone,
                        hint_text=hint_text,
                    )
                    return VisionAnalysis(
                        caption=caption,
                        result=PerceptionResult(detections=detections, provider_mode="gemini"),
                    )
                except urllib.error.HTTPError as exc:
                    body = exc.read().decode("utf-8", errors="replace")[:200]
                    error_reason = f"{candidate_model} HTTP {exc.code}: {body}"
                    if exc.code in {404, 429, 500, 503}:
                        continue
                    break
                except TimeoutError as exc:
                    error_reason = f"{candidate_model}: {exc}"
                    continue
                except (urllib.error.URLError, ValueError, KeyError, json.JSONDecodeError) as exc:
                    error_reason = f"{candidate_model}: {exc}"
                    break

        if hint_text.strip():
            fallback_caption = hint_text.strip()
        elif error_reason:
            fallback_caption = f"Vision fallback at {zone} ({error_reason})."
        else:
            fallback_caption = f"Visual frame uploaded at {zone} (deterministic fallback; set GEMINI_API_KEY for VLM captioning)."

        dummy_tick = FrameTick(
            frame_id=0,
            ts=ts,
            telemetry=Telemetry(zone=zone, x=50.0, y=50.0, alt_m=30.0, battery_pct=85.0, gps_ok=True, docked=False),
            frame_text=fallback_caption,
        )
        fb_result = self.text_fallback.extract(dummy_tick)
        return VisionAnalysis(caption=fallback_caption, result=fb_result, error_reason=error_reason)

    def _call_gemini_vision(
        self,
        *,
        model: str,
        image_b64: str,
        mime_type: str,
        zone: str,
        hint_text: str,
    ) -> tuple[str, list[Detection]]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
            f":generateContent?key={self.api_key}"
        )
        prompt = (
            "You are a property security drone vision analyst. Inspect this image frame and return JSON ONLY "
            'with keys: "caption" (one concise security observation sentence) and "detections" (list of objects). '
            "Each detection item must have: canonical_type (truck|van|car|person|hazard), raw_label, "
            "attrs (dict with optional color, make, model, plate, clothing), activity, "
            f"zone_mentioned (default '{zone}' unless clearly another zone), hazard_flags (list from fire,smoke,person_down,forced_gate), confidence (0-1). "
            + (f"Operator hint: {hint_text}" if hint_text else "")
        )
        body = json.dumps(
            {
                "contents": [
                    {
                        "parts": [
                            {"text": prompt},
                            {"inline_data": {"mime_type": mime_type, "data": image_b64}},
                        ]
                    }
                ],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "temperature": 0.0,
                    "maxOutputTokens": 1024,
                },
            }
        ).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        text_out = payload["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text_out)
        if isinstance(parsed, list):
            parsed = parsed[0] if parsed and isinstance(parsed[0], dict) else {"detections": parsed}
        caption = str(parsed.get("caption", "")).strip() or f"Drone visual observation at {zone}."
        detections: list[Detection] = []
        for item in parsed.get("detections") or []:
            if not isinstance(item, dict):
                continue
            detections.append(
                Detection(
                    canonical_type=str(item.get("canonical_type", "unknown")).lower(),
                    raw_label=str(item.get("raw_label", "object")),
                    attrs={str(k): str(v).lower() if k == "color" else str(v) for k, v in dict(item.get("attrs") or {}).items()},
                    activity=str(item.get("activity", "spotted")),
                    zone_mentioned=item.get("zone_mentioned") or zone,
                    hazard_flags=tuple(str(x) for x in (item.get("hazard_flags") or [])),
                    confidence=float(item.get("confidence", 0.85)),
                )
            )
        return caption, detections
