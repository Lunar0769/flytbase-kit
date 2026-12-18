from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from typing import Any

from storage.db import Database
from storage.index import FrameIndex


def _format_entity_label(ent: dict[str, Any]) -> str:
    attrs = ent.get("attrs", {})
    parts = [attrs.get("color", ""), attrs.get("make", ""), attrs.get("model", "")]
    base = " ".join(p for p in parts if p).strip()
    if not base:
        base = ent["canonical_type"]
    elif ent["canonical_type"] == "person":
        base = f"{base} person"
    if attrs.get("clothing"):
        base += f" ({attrs['clothing']})"
    if attrs.get("plate"):
        base += f" [{attrs['plate']}]"
    return base


class QueryAgent:
    """Tool-calling Q&A agent grounded strictly in SQLite structured facts and FTS5 frames."""

    def __init__(
        self,
        db: Database,
        index: FrameIndex,
        property_tz: str = "Asia/Kolkata",
        api_key: str | None = None,
        model: str | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        self.db = db
        self.index = index
        self.property_tz = property_tz
        self.api_key = os.environ.get("GEMINI_API_KEY", "").strip() if api_key is None else api_key.strip()
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
        self.timeout_s = timeout_s

    def answer(self, question: str) -> dict[str, Any]:
        q_clean = question.strip()
        q_lower = q_clean.lower()
        tools_used: list[str] = []
        cited_ids: list[int] = []

        stats = self.index.stats()
        tools_used.append("stats")
        entities = self.db.fetch_entities()
        alerts = self.db.fetch_alerts()

        # Route 1: Alert / why / incident questions
        if any(w in q_lower for w in ("alert", "why", "loiter", "hazard", "emergency", "conflict", "alarm")):
            tools_used.append("alerts")
            if not alerts:
                draft = f"No alerts were raised across {stats['frames']} processed frames."
            else:
                lines = []
                for a in alerts[:8]:
                    fids = [int(x) for x in a["evidence_frame_ids"]]
                    cited_ids.extend(fids)
                    lines.append(
                        f"{a['severity']} {a['rule_id']} at {a['zone']} ({a['status']}): "
                        f"{a['explanation']} Recommended: {a['recommended_action']} [frames: {fids}]"
                    )
                draft = f"{len(alerts)} alert(s) recorded. " + " | ".join(lines)

        # Route 2: Visit count / repeat-entry questions
        elif any(w in q_lower for w in ("how many times", "visits", "enter", "re-enter", "twice", "repeat")):
            tools_used.extend(["entities", "visits"])
            q_tokens = set(re.findall(r"[a-z0-9]+", q_lower))
            matched = [
                e for e in entities
                if e["canonical_type"] in q_tokens
                or any(str(v).lower() in q_tokens for v in e["attrs"].values())
            ]
            target = matched or entities
            if not target:
                draft = "No tracked entities matched that query."
            else:
                parts = []
                for ent in target[:5]:
                    sightings = self.db.fetch_sightings(ent["entity_id"])
                    fids = [int(s["frame_id"]) for s in sightings]
                    cited_ids.extend(fids)
                    label = _format_entity_label(ent)
                    parts.append(
                        f"{label} ({ent['entity_id']}) recorded {ent['visits_today']} visit(s) "
                        f"across frames {fids}"
                    )
                draft = "; ".join(parts) + "."

        # Route 3: Broad summary / "What objects were in the video?"
        elif any(w in q_lower for w in ("what objects", "summarize", "summary", "overview", "what happened")):
            tools_used.extend(["entities", "summaries(hour)"])
            by_type = stats.get("detections_by_type", {})
            if not entities and not by_type:
                draft = f"Processed {stats['frames']} frames; no vehicles, people, or hazards were detected."
            else:
                type_summary = ", ".join(f"{k}: {v} detections" for k, v in sorted(by_type.items()))
                ent_labels = []
                for ent in entities[:8]:
                    sightings = self.db.fetch_sightings(ent["entity_id"])
                    if sightings:
                        cited_ids.append(int(sightings[0]["frame_id"]))
                    ent_labels.append(f"{_format_entity_label(ent)} ({ent['visits_today']} visit)")
                hour_sums = self.db.fetch_summaries(level="hour")
                window_note = f" Timeline spans {len(hour_sums)} hourly segment(s)." if hour_sums else ""
                draft = (
                    f"Across {stats['frames']} frames, tracked {len(entities)} entity(ies) "
                    f"[{type_summary}]: {'; '.join(ent_labels)}. "
                    f"Open alerts: {stats['open_alerts']}, closed alerts: {stats['closed_alerts']}.{window_note}"
                )

        # Route 4: Targeted FTS5 + synonym frame search
        else:
            tools_used.append("search(expanded)")
            hits = self.index.search(q_clean, k=10, mode="expanded")
            if not hits:
                draft = f"No indexed frames matched '{q_clean}' across {stats['frames']} total frames."
            else:
                cited_ids.extend(int(h["frame_id"]) for h in hits)
                snippets = [f"#{h['frame_id']} ({h['ts'][11:16]} {h['zone']}): {h['caption']}" for h in hits[:6]]
                draft = f"Found {len(hits)} matching frame(s): " + " | ".join(snippets)

        unique_cited = list(dict.fromkeys(cited_ids))
        context_tokens_est = max(1, len(draft) // 4)

        if self.api_key:
            try:
                polished = self._polish_with_gemini(q_clean, draft, unique_cited)
                return {
                    "answer": polished,
                    "cited_frame_ids": unique_cited,
                    "tools_used": tools_used,
                    "mode": "gemini",
                    "context_tokens_est": context_tokens_est,
                }
            except (urllib.error.URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError):
                pass

        return {
            "answer": draft,
            "cited_frame_ids": unique_cited,
            "tools_used": tools_used,
            "mode": "deterministic_fallback",
            "context_tokens_est": context_tokens_est,
        }

    def _polish_with_gemini(self, question: str, grounded_facts: str, cited_ids: list[int]) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}"
            f":generateContent?key={self.api_key}"
        )
        prompt = (
            "Answer the property security question in 1-3 concise sentences using ONLY the verified facts below. "
            "Do not change any numbers, counts, or frame IDs. Cite relevant frame IDs like #1, #4.\n"
            f"Question: {question}\n"
            f"Verified facts: {grounded_facts}\n"
            f"Cited frame_ids: {cited_ids}"
        )
        body = json.dumps(
            {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.0, "maxOutputTokens": 180},
            }
        ).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        text_out = str(payload["candidates"][0]["content"]["parts"][0]["text"]).strip()
        if not text_out:
            raise ValueError("Empty Gemini answer")
        return text_out
