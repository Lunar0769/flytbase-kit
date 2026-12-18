# Drone Security Analyst Agent (FlytBase hiring assignment)

## Context
A hiring prototype. It is judged on (a) a DEPLOYED link, (b) a written report, (c) a 5-8 minute voiceover video. Code is NOT reviewed.
Deadline: Sat 19 Dec 2026, 10:25 IST. Internal submit-by: 10:00 IST.

Scoring weights:
- Correctness and model performance 25%: frames described meaningfully, relevant alerts AND recommendations.
- Reasoning and scalability 25%: context kept and used across the whole video; scaling thought through.
- Experimentation and innovation 30%: a fresh approach, backed by what was tried and why.
- Documentation and process 20%: clear report, explained design, walkthrough of how I actually work.

## The owner is being evaluated, not you
- The owner must explain every module on camera. Never write code they could not explain.
- After each slice give a 5-line "explain it back": what it does, why this design, what alternative was rejected, how it fails, how it scales.
- Challenge weak ideas directly and say why. Do not flatter. Prefer a blunt "this will break because..." over agreement.
- Small, boring, readable code beats clever code. Name any framework you add and what it buys.

## Product requirements (from the brief, never drop these)
1. Process simulated telemetry and video frames (text descriptions are acceptable; real video is a stretch goal).
2. Identify and log objects/events (vehicles, people) with context. Example log: "Blue Ford F150 spotted at garage, 12:00."
3. Raise alerts from rules I define. Example: "Person loitering at main gate, 00:01."
4. Frame-by-frame index queryable by time and by object ("show all truck events").
5. Tests, e.g. "truck logged correctly", "alert raised at midnight".
Brownie points: dashboard, one-sentence video summary, follow-up Q&A ("What objects were in the video?").

## Architecture (change only through /plan, with a recorded reason)
FrameSource -> Perception (text/video -> structured detections) -> EntityMemory (re-identification, visits, dwell)
-> EventLog -> RulesEngine -> Alerts (+ recommendations)
Index (SQLite + FTS5, optional embeddings) <- QueryAgent (tool-calling over the index) <- API/Dashboard.
Stack: Python 3.11+, FastAPI, SQLite, pytest, one static single-page dashboard served by FastAPI, ONE Docker container deployment.
LLM: Gemini via `GEMINI_API_KEY` (env) behind an interface. Every LLM-dependent path has a deterministic fallback so the deployed demo never dies on quota or network.

## Non-negotiables
- Time comes from the frame, never the wall clock. Property timezone is config. Test the 23:59:59 -> 00:00:00 boundary and out-of-order frames.
- Ground-truth labels live in separate files from pipeline input (no label leakage).
- Every alert carries: rule_id, severity, evidence frame_ids, human explanation, recommended action.
- Counts, alerts and entity facts come from structured data. LLM summaries are for humans and Q&A only, never the source of truth.
- No secrets in the repo. `.env` is git-ignored. Any endpoint that calls an LLM has a rate limit and an input-size cap.
- A slice is done only when tests pass. Run them and show the output.
- Never invent numbers for docs. Report metrics come from `python -m eval.run` output.
- Prefer finishing a thin end-to-end slice over polishing one layer. Deployed-and-ugly beats local-and-beautiful.

## Working style
- Anything over ~30 minutes of work starts with `/plan` or `/build-slice`.
- Keep docs/PROMPT_LOG.md and docs/EXPERIMENTS.md current (see .agents/rules/evidence-log.md).
- Verify UI changes in the browser tool and attach screenshots to the walkthrough artifact.
- Skills in .agents/skills hold the domain playbooks. Read the matching skill before working on its area.
