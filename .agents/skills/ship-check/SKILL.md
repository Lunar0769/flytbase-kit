---
name: ship-check
description: Pre-submission audit of the deployed app, tests, report, video and links. Outputs PASS/FAIL per item.
---

# /ship-check

Run everything you can and report PASS/FAIL with evidence for each item.

1. Tests: run the full suite and `python -m eval.run`. Paste the summary. Confirm the report's numbers match this fresh run.
2. Fallback: start the app with NO `GEMINI_API_KEY`. Confirm every demo path still works.
3. Deployed URL: open it in a clean browser session. Confirm the default scenario replays, alerts show recommendations, search works, chat answers, inject-a-frame works. Capture screenshots. Check `/healthz`.
4. Hardening: confirm rate limits and input-size caps on LLM endpoints, no secrets in the repo or logs (grep for key patterns), `.env` ignored.
5. Report: confirm it covers every section in the report-and-video skill, every number is traceable, simulated parts are labelled, and the share link is "anyone with the link".
6. Video checklist for me (you cannot verify these): voiceover audible, 5-8 minutes, about 20% process and 80% demo, share link works in incognito.
7. Submission: list the three links to paste into the portal and remind me the cutoff is 10:25 IST, aim to submit by 10:00.
