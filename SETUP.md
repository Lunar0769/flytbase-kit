# Antigravity setup and tonight's plan

Now: Fri 18 Dec, evening IST. Hard deadline: Sat 19 Dec, 10:25 IST. Submit by 10:00.

## 1. Install the kit (10 minutes)
1. `mkdir drone-agent && cd drone-agent && git init`
2. Unzip this kit INTO that folder so `AGENTS.md` and `.agents/` sit at the repo root.
3. Add a `.gitignore` containing `.env`, `__pycache__/`, `*.db`, `.venv/`.
4. Get a Gemini API key from Google AI Studio and put `GEMINI_API_KEY=...` in `.env`.
5. Open the folder in Antigravity (File > Open Folder / Add Folder to Workspace).

## 2. Verify Antigravity actually loaded it (do not skip)
- Open the Customizations panel in the agent side panel. You should see the 7 skills and the rules. If not, check the paths: workspace skills live in `.agents/skills/<name>/SKILL.md`, rules in `.agents/rules/*.md` (flat, no subfolders), plus `AGENTS.md` at the root. The older `.agent/` spelling is also read, but `.agents/` is the current one.
- Type `/` in the agent chat. You should see `plan`, `build-slice`, `grill-me`, `ship-check`.
- If a rule shows an activation mode, set `evidence-log` to Always On.
- Ask the agent: "What rules and skills are you using for this workspace?" If it cannot list them, fix that before building anything.
- Keep terminal command execution on ask/allowlist. Do not grant blanket auto-run.

## 3. Think, then prompt
1. Fill in `docs/00_MY_THINKING.md` yourself. 10 minutes, no AI.
2. Start a screen recording. Reuse the best 60-90 seconds in the video's process segment.
3. Rewrite `docs/KICKOFF_PROMPT.md` in your own voice, paste it, let `/plan` run.
4. Read the plan critically. Reject at least one thing and say why in `docs/PROMPT_LOG.md`.

## 4. Build order (vertical slices, deploy early)
1. Data and pipeline spine: scenarios, perception, event log, tests.
2. Entity memory plus rules and alerts, tests for midnight, noon-benign, repeat vehicle.
3. Frame index plus query API.
4. API + thin dashboard + DEPLOY. Get a live URL tonight.
5. Eval harness and 3 experiments.
6. Query agent, summary banner, inject-a-frame, polish.
7. Stretch only if everything above is done: real video via Gemini vision into the same pipeline.

## 5. Clock (IST)
- 21:00-21:45 setup, thinking doc, kickoff, `/plan`
- 21:45-00:45 slices 1-3
- 00:45-02:15 slice 4, live URL
- 02:15-06:00 SLEEP. Writing the report and recording voiceover on no sleep produces a worse submission.
- 06:00-07:15 eval, experiments, slice 6
- 07:15-08:30 report (draft from PROMPT_LOG, EXPERIMENTS, eval output)
- 08:30-09:30 `/grill-me`, record video, re-record if needed
- 09:30-10:00 `/ship-check`, test all three links in incognito, SUBMIT

## 6. Deadline ambiguity
The PDF says "2 days from the time you receive this" but the email says Saturday 19 Dec, 10:25 am IST. Check the portal tonight for the real cutoff. You may also email careers@flytbase.com (the PDF lists hello@flytbase.com) to confirm, but plan as if there is no extension.

## 7. Cut list if you fall behind (cut in this order)
Real video stretch, embeddings experiment, drone_task recommendations, entity cards polish. Never cut: deployed link, tests, alert recommendations, the report, the voiceover video.
