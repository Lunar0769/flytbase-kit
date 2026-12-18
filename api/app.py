from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from data.gen import DEFAULT_SCENARIOS_DIR
from pipeline.ingest import load_scenario_jsonl
from pipeline.memory import EntityMemory
from pipeline.models import FrameTick, Telemetry
from pipeline.perception import GeminiPerceptionProvider
from pipeline.query_agent import QueryAgent
from pipeline.rules import RulesEngine, load_property_config
from pipeline.runner import process_ticks
from pipeline.summaries import build_hierarchical_summaries
from pipeline.vision import PrecomputedPerceptionProvider, VisionPerceptionProvider
from storage.db import Database
from storage.index import FrameIndex

MAX_FRAMES_IN_DB = 5000


class SlidingWindowRateLimiter:
    """Simple per-IP sliding-window rate limiter for LLM-capable endpoints."""

    def __init__(self, max_requests: int = 20, window_s: float = 60.0) -> None:
        self.max_requests = max(1, max_requests)
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client_key: str) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[client_key]
            cutoff = now - self.window_s
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                raise HTTPException(status_code=429, detail="Rate limit exceeded; try again shortly.")
            q.append(now)


class ReplayRequest(BaseModel):
    scenario: str = Field(min_length=1, max_length=64)


class InjectFrameRequest(BaseModel):
    ts: str = Field(min_length=1, max_length=64)
    zone: str = Field(min_length=1, max_length=64)
    frame_text: str = Field(min_length=1, max_length=500)
    alt_m: float = Field(default=30.0, ge=0.0, le=500.0)
    battery_pct: float = Field(default=85.0, ge=0.0, le=100.0)
    gps_ok: bool = True
    docked: bool = False


class InjectImageRequest(BaseModel):
    ts: str = Field(min_length=1, max_length=64)
    zone: str = Field(min_length=1, max_length=64)
    image_b64: str = Field(min_length=8, max_length=2_500_000)
    mime_type: str = Field(default="image/jpeg", pattern="^image/(jpeg|png|webp)$")
    hint_text: str = Field(default="", max_length=300)
    alt_m: float = Field(default=30.0, ge=0.0, le=500.0)
    battery_pct: float = Field(default=85.0, ge=0.0, le=100.0)
    gps_ok: bool = True
    docked: bool = False


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=300)


def create_app(
    *,
    db_path: Path | str | None = None,
    scenarios_dir: Path | None = None,
    property_cfg_path: Path | None = None,
    default_scenario: str = "normal_day",
    llm_rate_limit: int | None = None,
) -> FastAPI:
    resolved_db = Path(db_path or os.environ.get("DB_PATH", "drone_agent.db"))
    resolved_scenarios = Path(scenarios_dir or DEFAULT_SCENARIOS_DIR)
    static_index = Path(__file__).resolve().parent.parent / "static" / "index.html"
    property_cfg = load_property_config(property_cfg_path)
    property_tz = os.environ.get("PROPERTY_TZ", property_cfg.get("timezone", "Asia/Kolkata"))
    rate_limit = llm_rate_limit if llm_rate_limit is not None else int(os.environ.get("LLM_RATE_LIMIT", "20"))

    db = Database(resolved_db)
    perception = GeminiPerceptionProvider()
    vision = VisionPerceptionProvider()
    memory = EntityMemory(db=db, property_tz=property_tz)
    rules = RulesEngine(db=db, property_cfg=property_cfg)
    index = FrameIndex(db=db, property_tz=property_tz)
    query_agent = QueryAgent(db=db, index=index, property_tz=property_tz)
    write_lock = threading.Lock()
    limiter = SlidingWindowRateLimiter(max_requests=rate_limit, window_s=60.0)
    state: dict[str, Any] = {"active_scenario": default_scenario}

    def _run_scenario(name: str) -> dict[str, Any]:
        scen_file = resolved_scenarios / f"{name}.jsonl"
        if not scen_file.exists():
            raise HTTPException(status_code=404, detail=f"Unknown scenario '{name}'")
        ticks = load_scenario_jsonl(scen_file)
        with write_lock:
            db.reset_all()
            count = process_ticks(
                ticks,
                db=db,
                perception=perception,
                property_tz=property_tz,
                memory=memory,
                rules=rules,
            )
            build_hierarchical_summaries(db=db, property_tz=property_tz)
            state["active_scenario"] = name
        return {"scenario": name, "frames_processed": count, "stats": index.stats()}

    def _zone_center(zone_id: str) -> tuple[float, float]:
        poly = property_cfg.get("zones", {}).get(zone_id, {}).get("polygon")
        if not poly:
            return (50.0, 50.0)
        xs = [float(p[0]) for p in poly]
        ys = [float(p[1]) for p in poly]
        return (round(sum(xs) / len(xs), 2), round(sum(ys) / len(ys), 2))

    def _build_summary_text() -> str:
        st = index.stats()
        alerts = db.fetch_alerts()
        entities = db.fetch_entities()
        scen = state["active_scenario"]
        if not alerts:
            return (
                f"Scenario '{scen}': {st['frames']} frames processed, "
                f"{len(entities)} tracked entities, and 0 security or safety alerts."
            )
        sev_order = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1, "INFO": 0}
        top = max(alerts, key=lambda a: (sev_order.get(a["severity"], 0), a["ts_epoch"]))
        return (
            f"Scenario '{scen}': {st['frames']} frames, {len(entities)} entities, "
            f"{len(alerts)} alert(s) — highest is {top['severity']} {top['rule_id']} at {top['zone']}."
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if db.count_frames() == 0 and (resolved_scenarios / f"{default_scenario}.jsonl").exists():
            _run_scenario(default_scenario)
        yield

    app = FastAPI(title="Drone Security Analyst Agent", version="0.5.0", lifespan=lifespan)

    @app.get("/", include_in_schema=False)
    def root_dashboard() -> FileResponse:
        if not static_index.exists():
            raise HTTPException(status_code=404, detail="Dashboard file missing")
        return FileResponse(static_index, media_type="text/html")

    @app.get("/summary")
    def get_summary() -> dict[str, Any]:
        return {
            "summary": _build_summary_text(),
            "mode": "deterministic_fallback",
            "stats": index.stats(),
            "active_scenario": state["active_scenario"],
        }

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "frames_count": db.count_frames(),
            "active_scenario": state["active_scenario"],
            "llm_mode": "gemini" if perception.is_live_configured else "deterministic_fallback",
            "property_tz": property_tz,
        }

    @app.get("/scenarios")
    def list_scenarios() -> dict[str, Any]:
        files = sorted(p.stem for p in resolved_scenarios.glob("*.jsonl"))
        return {
            "scenarios": files,
            "active_scenario": state["active_scenario"],
            "property": property_cfg,
        }

    @app.post("/replay")
    def replay_scenario(req: ReplayRequest) -> dict[str, Any]:
        return _run_scenario(req.scenario)

    @app.post("/reset")
    def reset_memory() -> dict[str, Any]:
        with write_lock:
            db.reset_all()
            state["active_scenario"] = "clean_session"
        return {"status": "reset", "active_scenario": state["active_scenario"], "stats": index.stats()}

    @app.post("/frames/inject")
    def inject_frame(req: InjectFrameRequest, request: Request) -> dict[str, Any]:
        client_ip = request.client.host if request.client else "unknown"
        limiter.check(client_ip)

        with write_lock:
            if db.count_frames() >= MAX_FRAMES_IN_DB:
                raise HTTPException(status_code=429, detail="Demo database frame cap reached; replay a scenario to reset.")
            next_id = db.max_frame_id() + 1
            zx, zy = _zone_center(req.zone)
            tick = FrameTick(
                frame_id=next_id,
                ts=req.ts,
                telemetry=Telemetry(
                    zone=req.zone,
                    x=zx,
                    y=zy,
                    alt_m=req.alt_m,
                    battery_pct=req.battery_pct,
                    gps_ok=req.gps_ok,
                    docked=req.docked,
                ),
                frame_text=req.frame_text,
            )
            try:
                process_ticks(
                    [tick],
                    db=db,
                    perception=perception,
                    property_tz=property_tz,
                    memory=memory,
                    rules=rules,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            build_hierarchical_summaries(db=db, property_tz=property_tz)
            hydrated = index._fetch_frames_by_ids([next_id])
            frame_data = hydrated[0] if hydrated else {"frame_id": next_id}
            alerts = db.fetch_alerts()
        return {
            "frame": frame_data,
            "provider_mode": frame_data.get("provider_mode", "deterministic_fallback"),
            "alerts": alerts,
            "stats": index.stats(),
        }

    @app.post("/frames/inject-image")
    def inject_image_frame(req: InjectImageRequest, request: Request) -> dict[str, Any]:
        client_ip = request.client.host if request.client else "unknown"
        limiter.check(client_ip)

        try:
            analysis = vision.analyze_image(
                image_b64=req.image_b64,
                mime_type=req.mime_type,
                ts=req.ts,
                zone=req.zone,
                hint_text=req.hint_text,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        with write_lock:
            if db.count_frames() >= MAX_FRAMES_IN_DB:
                raise HTTPException(status_code=429, detail="Demo database frame cap reached; replay a scenario to reset.")
            next_id = db.max_frame_id() + 1
            zx, zy = _zone_center(req.zone)
            tick = FrameTick(
                frame_id=next_id,
                ts=req.ts,
                telemetry=Telemetry(
                    zone=req.zone,
                    x=zx,
                    y=zy,
                    alt_m=req.alt_m,
                    battery_pct=req.battery_pct,
                    gps_ok=req.gps_ok,
                    docked=req.docked,
                ),
                frame_text=analysis.caption,
            )
            try:
                process_ticks(
                    [tick],
                    db=db,
                    perception=PrecomputedPerceptionProvider(analysis.result),
                    property_tz=property_tz,
                    memory=memory,
                    rules=rules,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            build_hierarchical_summaries(db=db, property_tz=property_tz)
            hydrated = index._fetch_frames_by_ids([next_id])
            frame_data = hydrated[0] if hydrated else {"frame_id": next_id}
            alerts = db.fetch_alerts()
        return {
            "frame": frame_data,
            "provider_mode": analysis.result.provider_mode,
            "vision_error": analysis.error_reason,
            "alerts": alerts,
            "stats": index.stats(),
        }

    @app.get("/query")
    def query_frames(
        q: str | None = Query(default=None, max_length=300),
        type: str | None = Query(default=None, max_length=32),
        start: str | None = Query(default=None, max_length=64),
        end: str | None = Query(default=None, max_length=64),
        zone: str | None = Query(default=None, max_length=64),
        entity_id: str | None = Query(default=None, max_length=64),
        mode: str = Query(default="expanded", pattern="^(fts_raw|expanded|hybrid)$"),
        k: int = Query(default=20, ge=1, le=200),
    ) -> dict[str, Any]:
        if start and end and not q and not type and not entity_id:
            frames = index.by_time(start=start, end=end, zone=zone)
        elif (type or entity_id) and not q:
            time_range = (start, end) if start and end else None
            frames = index.by_object(canonical_type=type, entity_id=entity_id, time_range=time_range)
        elif q:
            frames = index.search(q, k=k, mode=mode)
            if zone:
                frames = [f for f in frames if f["zone"] == zone]
        else:
            frames = index._hydrate_frames(db.fetch_frames()[:k])
        return {
            "frame_ids": [int(f["frame_id"]) for f in frames],
            "count": len(frames),
            "mode": mode,
            "frames": frames,
        }

    @app.get("/alerts")
    def get_alerts(status: str | None = Query(default=None, pattern="^(open|closed)$")) -> dict[str, Any]:
        return {"alerts": db.fetch_alerts(status=status)}

    @app.get("/entities")
    def get_entities(type: str | None = Query(default=None, max_length=32)) -> dict[str, Any]:
        entities = db.fetch_entities(canonical_type=type)
        for ent in entities:
            ent["visits"] = db.fetch_visits(entity_id=ent["entity_id"])
            ent["dwell_current_zone_s"] = memory.dwell_seconds(ent["entity_id"], ent["last_zone"])
        return {"entities": entities}

    @app.get("/events")
    def get_events() -> dict[str, Any]:
        return {"events": db.fetch_events()}

    @app.get("/frames")
    def get_frames(limit: int = Query(default=250, ge=1, le=2500)) -> dict[str, Any]:
        rows = db.fetch_frames()[:limit]
        return {"frames": index._hydrate_frames(rows), "total": db.count_frames()}

    @app.get("/summaries")
    def get_summaries(level: str | None = Query(default=None, pattern="^(minute|hour|day)$")) -> dict[str, Any]:
        return {"summaries": db.fetch_summaries(level=level)}

    @app.post("/chat")
    def chat_with_agent(req: ChatRequest, request: Request) -> dict[str, Any]:
        client_ip = request.client.host if request.client else "unknown"
        limiter.check(client_ip)
        return query_agent.answer(req.question)

    return app


app = create_app()
