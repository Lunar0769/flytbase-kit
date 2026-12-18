---
name: dashboard-deploy
description: Build the presentable dashboard and deploy the whole app as one container with a public URL that survives reviewers poking at it. Use when working on the UI, the API surface for it, the Dockerfile, or deployment and hardening.
---

# Dashboard and deployment

Reviewers open the deployed link, try it, and read the report. They do not read code. The first 30 seconds on the page decide a lot.

## Dashboard must-haves
- Loads with a demo scenario already selected and replaying. Zero setup, no login.
- Scenario selector (includes the benign and emergency ones) and replay controls (play, pause, speed, scrub to time).
- Property zone map (SVG) with drone position and entity markers moving as frames arrive.
- Alerts feed: severity colour, rule, explanation, evidence frames, recommended action. Click an alert to jump to its frames.
- Event log: lines like "Blue Ford F150 spotted at garage, 12:00."
- Entity cards: type, attributes, visit count, dwell, first/last seen.
- Frame index search: free text + type + time range ("show all truck events").
- Ask-the-agent chat for follow-ups ("What objects were in the video?") with cited frame ids.
- One-sentence video/day summary banner.
- "Inject a frame" box: reviewer types a frame description + telemetry and watches the agent react. This is how they test dynamic inputs.
- Status badge: "LLM live" vs "fallback mode".

## Design
Dark ops-centre feel, restrained palette, severity colours that stay legible (check contrast), real typography scale, real empty/loading/error states. Do not ship default-library styling. Simple, dense, readable beats flashy. Verify in the browser tool at desktop and laptop widths and attach screenshots.

## Deployment
- One Dockerfile. FastAPI serves the API and the static dashboard. SQLite file is rebuilt from scenarios on start (idempotent), so there is no external DB to break.
- `/healthz` endpoint. Config only via env vars: `GEMINI_API_KEY`, `PROPERTY_TZ`, `LLM_RATE_LIMIT`.
- Deterministic fallback for every LLM path. Demo must work with the key missing or the quota exhausted.
- Rate limit and size-cap LLM endpoints. Reviewers will paste weird input.
- Free tiers sleep. Hit the URL before submitting, and note in the report that the first load may take a moment.
- Deploy a thin version EARLY (first night, even if ugly) and redeploy on every slice. Do not leave deployment for the last hour.

## Done when
- The URL works in an incognito window on a different network/device, fallback mode works, and `/healthz` is green.
