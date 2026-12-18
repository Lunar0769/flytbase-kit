# Experiments

One change at a time, fixed seeds, same scenarios. Numbers only from a command output (paste the command).

Command run for baseline & benchmark:
```powershell
.\.venv\Scripts\python.exe -m eval.run --bench-100k
.\.venv\Scripts\python.exe -m eval.experiments
```
Baseline eval (`eval/results/20261218T172758Z.md`): `scenarios=11, alert_P=0.830, alert_R=1.000, benign_high_FP=0, entity_acc=1.000, visit_acc=1.000, query_recall@10=0.955, max_p95_ms=5.93, llm_calls=0, llm_tokens=0` (held-out `held_out_night_yard`: `alert_P=0.75, alert_R=1.00, benign_high_FP=0, entity_acc=1.00, visit_acc=1.00, recall@10=1.00`).
100k-frame FTS5 benchmark: `bulk_ingest=126,473 frames/s (0.79s), p95_query_ms=8.58 ms`.

| ID | Hypothesis | Change | Metric before | Metric after | Decision | Why |
|---|---|---|---|---|---|---|
| E1 | Ontology-expanded FTS5 and hybrid RRF beat raw FTS5 on synonym queries (`pickup`/`lorry` -> `truck`). | Search mode: `fts_raw` -> `expanded` -> `hybrid` (`.\.venv\Scripts\python.exe -m eval.experiments`) | `fts_raw` recall@10 = `0.485` | `expanded` recall@10 = `0.955` (`hybrid` = `0.955`) | Keep `expanded` FTS5 as default | Captures synonyms and time tags with 0 extra model dependency; `hybrid` tied |
| E2 | Too-low merge threshold (`0.35`) causes false merges; `0.55` balances repeat-visit recall vs look-alike precision. | `MemoryConfig.merge_threshold` sweep: `0.35` -> `0.55` -> `0.75` -> `0.90` (`.\.venv\Scripts\python.exe -m eval.experiments`) | `t=0.35`: `ent=1.000 / vis=1.000` | `t=0.55..0.90`: `ent=1.000 / vis=1.000` | Select `0.55` with hard attribute gates | Hard conflict gates blocked look-alike merges regardless of threshold |
| E3 | Context modifiers eliminate high-severity false positives on daytime delivery activity without hurting emergency recall. | `RulesEngine(context_modifiers=False -> True)` (`.\.venv\Scripts\python.exe -m eval.experiments`) | `benign_FP=2`, `alert_P=0.739` | `benign_FP=0`, `alert_P=0.830`, `alert_R=1.000` | Ship `context_modifiers=True` | Eliminates daytime uniform false alarms while preserving `1.000` recall |
| E4 | Flash-Lite VLM variants beat full Flash on live single-frame latency without losing structured JSON extraction. | Live Vision probe across 7 Gemini models (`.\.venv\Scripts\python.exe -m tools.probe_gemini`) | `gemini-3.8-flash`: timeout (`>20.08s`) | `gemini-3.1-flash-lite`: `1.91s` (`gemini-flash-latest`: `3.27s`) | Default to `gemini-3.1-flash-lite` + failover chain | >10x faster Vision inference and avoids 503/timeout stalls |

## Negative results and surprises
- **E2 flat threshold sweep (`1.000` across `0.35..0.90`):** Hard attribute conflict gates (`color`, `make`, `model`, `plate`, `clothing`) plus full-attribute repeat-vehicle descriptions made the soft score bimodal (`None` vs `>=0.85`). Needs an explicit partial-attribute noisy re-ID scenario to stress the `[0.35, 0.75)` ambiguous band in evals.
- **`telemetry_faults` retrieval miss (`Recall@10 = 0.50`):** Query `"north fence patrol"` matched Frame 1 (`"Routine patrol along north fence."`) via strict `AND`, missing Frame 2 (`"Drone hovering near north fence."`) which lacked `"patrol"`.
- **SQLite per-call connection overhead on Windows:** Closing SQLite connections on every call fixed Windows `WinError 32` cleanup locks, but dropped `long_day` streaming ingest to `99.6 frames/s` (vs `126,473 frames/s` for batched SQLite inserts).

## Cut for time (goes in "next steps")
- Real video/image frame ingestion via Gemini Vision (`PerceptionProvider` interface is ready).
- Dense neural embeddings (`frame_embeddings`) vs FTS5 hybrid comparison.
- Automated closed-loop drone dispatch execution (kept as `drone_task` text recommendations).
