from __future__ import annotations

import argparse
import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from data.gen import DEFAULT_SCENARIOS_DIR
from pipeline.ingest import load_scenario_jsonl
from pipeline.memory import EntityMemory, MemoryConfig
from pipeline.perception import DeterministicPerceptionProvider
from pipeline.rules import SEVERITIES, RulesEngine, load_property_config
from pipeline.runner import process_ticks
from storage.db import Database
from storage.index import FrameIndex

BENIGN_SCENARIOS = frozenset({"normal_day", "noon_loiter_benign"})
RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _sev_gte(actual: str, minimum: str) -> bool:
    return SEVERITIES.index(actual) >= SEVERITIES.index(minimum)


def _match_expected_entity(exp: dict[str, Any], actual_entities: list[dict[str, Any]]) -> dict[str, Any] | None:
    for ent in actual_entities:
        if ent["canonical_type"] != exp["type"]:
            continue
        exp_attrs = exp.get("attrs", {})
        if all(ent["attrs"].get(k) == v for k, v in exp_attrs.items()):
            return ent
    return None


def evaluate_scenario(
    scenario_path: Path,
    truth_path: Path,
    *,
    memory_cfg: MemoryConfig | None = None,
    search_mode: str = "expanded",
    context_modifiers: bool = True,
) -> dict[str, Any]:
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    ticks = load_scenario_jsonl(scenario_path)
    property_cfg = load_property_config()
    property_tz = property_cfg.get("timezone", "Asia/Kolkata")

    with tempfile.TemporaryDirectory() as tmpdir:
        db = Database(Path(tmpdir) / "eval.db")
        memory = EntityMemory(db=db, property_tz=property_tz, config=memory_cfg or MemoryConfig())
        rules = RulesEngine(db=db, property_cfg=property_cfg, context_modifiers=context_modifiers)

        t0 = time.perf_counter()
        process_ticks(
            ticks,
            db=db,
            perception=DeterministicPerceptionProvider(),
            property_tz=property_tz,
            memory=memory,
            rules=rules,
        )
        ingest_s = max(1e-6, time.perf_counter() - t0)

        alerts = db.fetch_alerts()
        entities = db.fetch_entities()
        idx = FrameIndex(db=db, property_tz=property_tz)

        # 1. Alert precision / recall
        expected_alerts = truth.get("expected_alerts", [])
        matched_alert_ids: set[int] = set()
        tp = 0
        for exp in expected_alerts:
            hit = next(
                (
                    a
                    for a in alerts
                    if a["rule_id"] == exp["rule_id"]
                    and a["zone"] == exp["zone"]
                    and _sev_gte(a["severity"], exp.get("min_severity", "INFO"))
                ),
                None,
            )
            if hit is not None:
                tp += 1
                matched_alert_ids.add(hit["id"])

        benign_high_fp = 0
        if truth["scenario"] in BENIGN_SCENARIOS:
            benign_high_fp = sum(1 for a in alerts if a["severity"] in {"HIGH", "CRITICAL"})

        for forbidden in truth.get("expected_non_alerts", []):
            min_bad = forbidden.get("forbidden_min_severity", "LOW")
            for a in alerts:
                if a["rule_id"] == forbidden["rule_id"] and a["zone"] == forbidden["zone"] and _sev_gte(a["severity"], min_bad):
                    if truth["scenario"] not in BENIGN_SCENARIOS:
                        benign_high_fp += 1

        alert_recall = tp / len(expected_alerts) if expected_alerts else 1.0
        extra_alerts = max(0, len(alerts) - len(matched_alert_ids)) if expected_alerts else benign_high_fp
        alert_precision = tp / (tp + extra_alerts) if (tp + extra_alerts) > 0 else 1.0

        # 2. Entity & visit accuracy
        expected_entities = truth.get("expected_entities", [])
        matched_ents = 0
        matched_visits = 0
        used_ids: set[str] = set()
        for exp in expected_entities:
            pool = [e for e in entities if e["entity_id"] not in used_ids]
            match = _match_expected_entity(exp, pool)
            if match is not None:
                used_ids.add(match["entity_id"])
                matched_ents += 1
                if int(match["visits_today"]) == int(exp.get("visits", 1)):
                    matched_visits += 1
        entity_acc = matched_ents / len(expected_entities) if expected_entities else 1.0
        visit_acc = matched_visits / len(expected_entities) if expected_entities else 1.0

        # 3. Query recall@10 & p95 latency
        queries = truth.get("queries", [])
        recalls: list[float] = []
        latencies_ms: list[float] = []
        for q_item in queries:
            qt0 = time.perf_counter()
            hits = idx.search(q_item["q"], k=10, mode=search_mode)
            latencies_ms.append((time.perf_counter() - qt0) * 1000.0)
            returned_ids = {int(h["frame_id"]) for h in hits}
            expected_ids = {int(fid) for fid in q_item["frame_ids"]}
            recalls.append(len(returned_ids & expected_ids) / len(expected_ids) if expected_ids else 1.0)
        query_recall = sum(recalls) / len(recalls) if recalls else 1.0
        latencies_ms.sort()
        p95_ms = latencies_ms[int(0.95 * (len(latencies_ms) - 1))] if latencies_ms else 0.0

    return {
        "scenario": truth["scenario"],
        "held_out": bool(truth.get("held_out", False)),
        "frames": len(ticks),
        "alert_precision": alert_precision,
        "alert_recall": alert_recall,
        "benign_high_fp": benign_high_fp,
        "entity_acc": entity_acc,
        "visit_acc": visit_acc,
        "query_recall_at_k": query_recall,
        "ingest_fps": len(ticks) / ingest_s,
        "p95_query_ms": p95_ms,
        "llm_calls": 0,
        "llm_tokens": 0,
    }


def evaluate_all(
    *,
    scenarios_dir: Path = DEFAULT_SCENARIOS_DIR,
    output_dir: Path | None = RESULTS_DIR,
    scenario_filter: str | None = None,
    memory_cfg: MemoryConfig | None = None,
    search_mode: str = "expanded",
    context_modifiers: bool = True,
) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for jsonl_path in sorted(scenarios_dir.glob("*.jsonl")):
        name = jsonl_path.stem
        if scenario_filter and name != scenario_filter:
            continue
        truth_path = scenarios_dir / f"{name}.truth.json"
        if not truth_path.exists():
            continue
        rows.append(
            evaluate_scenario(
                jsonl_path,
                truth_path,
                memory_cfg=memory_cfg,
                search_mode=search_mode,
                context_modifiers=context_modifiers,
            )
        )

    n = max(1, len(rows))
    summary = {
        "scenarios": len(rows),
        "alert_precision": sum(r["alert_precision"] for r in rows) / n,
        "alert_recall": sum(r["alert_recall"] for r in rows) / n,
        "benign_high_fp": sum(r["benign_high_fp"] for r in rows),
        "entity_accuracy": sum(r["entity_acc"] for r in rows) / n,
        "visit_accuracy": sum(r["visit_acc"] for r in rows) / n,
        "query_recall_at_k": sum(r["query_recall_at_k"] for r in rows) / n,
        "avg_ingest_fps": sum(r["ingest_fps"] for r in rows) / n,
        "max_p95_query_ms": max((r["p95_query_ms"] for r in rows), default=0.0),
        "llm_calls": sum(r["llm_calls"] for r in rows),
        "llm_tokens": sum(r["llm_tokens"] for r in rows),
    }

    md_lines = [
        f"# Eval Run ({datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%SZ')})",
        "",
        "| Scenario | Held-out | Frames | Alert P | Alert R | Benign High FP | Entity Acc | Visit Acc | Recall@10 | Ingest FPS | p95 Query (ms) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        md_lines.append(
            f"| {r['scenario']} | {'yes' if r['held_out'] else 'no'} | {r['frames']} | "
            f"{r['alert_precision']:.2f} | {r['alert_recall']:.2f} | {r['benign_high_fp']} | "
            f"{r['entity_acc']:.2f} | {r['visit_acc']:.2f} | {r['query_recall_at_k']:.2f} | "
            f"{r['ingest_fps']:.1f} | {r['p95_query_ms']:.2f} |"
        )
    md_lines.extend(
        [
            "",
            f"**Summary:** scenarios={summary['scenarios']}, alert_P={summary['alert_precision']:.3f}, "
            f"alert_R={summary['alert_recall']:.3f}, benign_high_FP={summary['benign_high_fp']}, "
            f"entity_acc={summary['entity_accuracy']:.3f}, visit_acc={summary['visit_accuracy']:.3f}, "
            f"query_recall@10={summary['query_recall_at_k']:.3f}, max_p95_ms={summary['max_p95_query_ms']:.2f}, "
            f"llm_calls={summary['llm_calls']}, llm_tokens={summary['llm_tokens']}",
        ]
    )
    markdown = "\n".join(md_lines) + "\n"

    saved_path = ""
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_file = output_dir / f"{stamp}.md"
        out_file.write_text(markdown, encoding="utf-8")
        saved_path = str(out_file)

    return {"rows": rows, "summary": summary, "markdown": markdown, "saved_path": saved_path}


def benchmark_100k_index() -> str:
    """Measure SQLite + FTS5 ingest throughput and p95 search latency at 100,000 frames."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db = Database(Path(tmpdir) / "bench100k.db")
        t0 = time.perf_counter()
        with db._connect() as conn:
            frame_rows = []
            fts_rows = []
            for fid in range(1, 100_001):
                zone = "garage" if fid % 50 == 0 else "main_gate"
                cap = "Blue Ford F150 parked at garage." if fid % 500 == 0 else f"Routine patrol tick {fid} clear."
                ctypes = "truck" if fid % 500 == 0 else ""
                attrs = "blue Ford F150" if fid % 500 == 0 else ""
                frame_rows.append((fid, "2026-12-18T12:00:00+05:30", 1797575400.0 + fid, zone, None, cap, "deterministic_fallback"))
                fts_rows.append((fid, zone.replace("_", " "), cap, ctypes, attrs))
            conn.executemany(
                "INSERT INTO frames(frame_id, ts, ts_epoch, zone, telemetry_json, caption, provider_mode) VALUES (?, ?, ?, ?, ?, ?, ?)",
                frame_rows,
            )
            conn.executemany(
                "INSERT INTO frames_fts(frame_id, zone, caption, canonical_types, attrs_text) VALUES (?, ?, ?, ?, ?)",
                fts_rows,
            )
        ingest_s = time.perf_counter() - t0

        idx = FrameIndex(db=db)
        lat_ms: list[float] = []
        for _ in range(25):
            qt0 = time.perf_counter()
            hits = idx.search("show all truck events", k=20, mode="expanded")
            lat_ms.append((time.perf_counter() - qt0) * 1000.0)
            assert len(hits) == 20
        lat_ms.sort()
        p95 = lat_ms[int(0.95 * (len(lat_ms) - 1))]
    return f"100k-frame FTS5 benchmark: bulk_ingest={100_000 / ingest_s:,.0f} frames/s ({ingest_s:.2f}s), p95_query_ms={p95:.2f} ms"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run scenario evaluation suite.")
    parser.add_argument("--scenario", default=None, help="Run a single scenario by name.")
    parser.add_argument("--mode", default="expanded", choices=("fts_raw", "expanded", "hybrid"), help="Search mode.")
    parser.add_argument("--bench-100k", action="store_true", help="Also benchmark 100k-frame SQLite FTS5 query latency.")
    args = parser.parse_args()

    res = evaluate_all(scenario_filter=args.scenario, search_mode=args.mode)
    print(res["markdown"])
    print(f"Saved eval report to: {res['saved_path']}")
    if args.bench_100k:
        print(benchmark_100k_index())


if __name__ == "__main__":
    main()
