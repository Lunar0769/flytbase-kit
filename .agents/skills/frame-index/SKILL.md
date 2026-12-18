---
name: frame-index
description: Build the frame-by-frame index and query layer (SQLite + FTS5, optional embeddings, hybrid retrieval) queryable by time and by object. Use when working on storage, search, the query API, or "show all truck events" style queries.
---

# Frame index and retrieval

## What "frame-by-frame index" means here
Every frame is a row, queryable on its own, with its derived facts attached. It is not just a log file.

## Schema (SQLite, WAL mode)
- `frames(frame_id PK, ts, zone, telemetry_json, caption, segment_id)` index on `ts`, `zone`.
- `detections(id, frame_id, entity_id, type, attrs_json, zone, confidence)` index on `type`, `entity_id`.
- `events(id, ts, kind, entity_id, zone, text)` human-readable log lines, e.g. "Blue Ford F150 spotted at garage, 12:00."
- `alerts(...)` as defined in the alert-rules skill.
- `frames_fts` FTS5 over caption + flattened attrs (porter tokenizer).
- Optional: `frame_embeddings(frame_id, vector)`. Brute-force cosine in numpy is fine to ~100k frames; say so in the report and describe the production path (vector DB / sqlite-vec / pgvector).

## Query API (also exposed as agent tools)
`by_time(start, end, zone=None)`, `by_object(type=None, attrs=None, entity_id=None, time_range=None)`, `timeline(entity_id)`, `search(text, k)`, `stats(range)`.
Time inputs are interpreted in the property timezone.

## Retrieval problem to solve (this is an experiment)
"show all truck events" must match frames saying "pickup", "F-150", "lorry". Compare:
1. FTS5 only. 2. FTS5 + synonym/type-ontology expansion (type normalised at perception time). 3. Embeddings. 4. Hybrid with reciprocal rank fusion.
Measure recall@k on the labelled queries in each `*.truth.json`. Report the table honestly, including where the fancy option loses.

## Incremental and scale
- Index while ingesting (streaming), not as a batch afterwards.
- Benchmark on long_day and on a synthetic 100k-frame load: ingest rate and p95 query latency. Put real numbers in the report.
- Note in the report what changes at fleet scale: partitioning by property/day, time-series store for telemetry, object storage for clips, queue between perception and indexing.

## Done when
- "show all truck events", "what happened at the main gate between 00:00 and 01:00" and "everything entity X did" all return correct frame ids in tests.
