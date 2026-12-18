---
name: eval-and-experiments
description: Create the pytest suite, the scenario-based eval harness with precision/recall metrics, and the experiment protocol that feeds the report. Use when writing tests, measuring quality, or comparing design alternatives.
---

# Tests, evals, experiments

Experimentation and innovation is 30% of the score. "I tried X, measured, and chose Y because Z" is worth more than any feature.

## Test layers (pytest)
1. Unit: perception parser, matching function, each rule, time/timezone helpers.
2. Scenario: run a whole scenario through the pipeline and assert against truth (`tests/test_scenarios.py`).
3. Dynamic input: shuffled phrasing, duplicate/out-of-order frames, missing telemetry, 23:59:59 -> 00:00:00 boundary, huge input, empty input.
4. Emergency: fire/smoke, person down, forced gate. Assert CRITICAL and assert latency in frames.
5. API: endpoints return correct shapes; fallback mode works with NO API key.

Must-have named tests: `test_truck_logged_correctly`, `test_alert_raised_at_midnight`, `test_same_behaviour_noon_not_high_severity`, `test_repeat_vehicle_counts_two_visits`, `test_lookalikes_not_merged`, `test_sensor_conflict_flagged`, `test_query_all_truck_events`.

## Eval harness
`python -m eval.run [--scenario X] [--config Y]` prints a markdown table: alert precision/recall (by rule), false-positive count on benign scenarios, entity-count accuracy, visit-count accuracy, query recall@k, alert latency (frames), ingest throughput, LLM calls and tokens. Output is saved to `eval/results/<timestamp>.md`. Report numbers are pasted from here only.

## Experiment protocol
One change at a time, fixed seeds, same scenarios. Record in docs/EXPERIMENTS.md: hypothesis, change, metric before, metric after, decision, one-line reason. Negative results are valid and valuable.

Candidate experiments (pick 3-4 you can finish):
- E1 Perception: regex/keyword vs LLM structured extraction vs hybrid. Metric: detection F1, cost, latency.
- E2 Re-identification: threshold sweep for merge/split. Metric: entity and visit count accuracy.
- E3 Retrieval: FTS vs synonym expansion vs embeddings vs hybrid. Metric: recall@k.
- E4 Alerting: rules-only vs rules + LLM triage. Metric: false positives on benign scenarios, emergency recall, latency.
- E5 Context: full-history prompt vs retrieval + hierarchical summaries on long_day. Metric: answer accuracy and tokens.

## Rules
- Never tune on the same scenarios you report. Keep at least one held-out scenario.
- If an experiment cannot finish before the cutoff, drop it and write it under "next steps". Do not fake it.
