---
name: report-and-video
description: Produce the evaluation report (Google Doc/PDF) and the 5-8 minute video script from the project's real logs, experiments and metrics. Use when drafting the report, diagrams, or the walkthrough script.
---

# Report and video

The report carries as much weight as the build. Build it from docs/PROMPT_LOG.md, docs/EXPERIMENTS.md and eval results, not from memory.

## Report outline (aim for 5-7 pages, scannable)
1. Summary (5 lines): what it does, the one idea that is different, headline results.
2. Feature spec: value to a property owner; 2-3 key requirements. Concrete, in the owner's language.
3. Approach and architecture: diagram (Mermaid exported to PNG), data flow, storage, alerting. Decisions and rejected alternatives.
4. Assumptions: data, models, timezone, business hours, what "simulated" means.
5. Tool choices: why this model/DB/framework and what else was considered.
6. Experiments: the table from EXPERIMENTS.md with before/after numbers and decisions. This is the heart of the 30%.
7. Testing: layers, dynamic inputs, emergency scenarios, latest eval table.
8. Results: real frame descriptions, alerts with recommendations, query examples (screenshots).
9. Scalability: what breaks first at 10x/100x (VLM cost per frame, ingest, index size, alert fan-out) and the concrete path (edge motion/object pre-filter, keyframe sampling, queue, time-series store, vector index, per-property sharding, clip storage). Mention privacy/retention.
10. AI tool usage: specifics. "Antigravity drafted X; I rewrote the prompt for Y; it got Z wrong and I fixed it by W." Include failures.
11. Honest limitations and next steps.
12. New tools I learned (FTS5, embeddings, VLMs, Antigravity skills...) and how.

Rules: every number traces to a command output. Say what is simulated. Do not oversell.

## Video script (target 6:45, hard max 7:45, VOICEOVER REQUIRED)
- 0:00-0:20 What this is, what you will see.
- 0:20-1:40 PROCESS (about 20%): what I thought before prompting, the first prompt on screen, the plan the AI proposed and what I rejected or changed, one example where the AI was wrong.
- 1:40-6:15 DEMO (about 80%): replay the normal day and entity memory; midnight alert with recommendation; the same behaviour at noon NOT alerting (context); inject a live frame; "show all truck events"; follow-up question with cited frames; emergency scenario; one chart/number from the eval or scale test; one experiment result and the decision it drove.
- 6:15-6:45 What I would do next, close.
Record after /grill-me so you can answer your own design questions without hesitation. Check audio first. Share link must be viewable by anyone (test in incognito).
