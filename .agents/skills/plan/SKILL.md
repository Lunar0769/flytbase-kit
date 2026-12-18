---
name: plan
description: Interrogate the problem, write the spec and architecture, red-team them, and propose time-boxed vertical slices. No code.
---

# /plan

Do NOT write implementation code in this workflow.

1. Read AGENTS.md, docs/00_MY_THINKING.md and every skill in .agents/skills.
2. List the 5 biggest risks and ambiguities in the brief. Ask me at most 3 questions, and only ones that block the design. For everything else state an assumption and move on.
3. Write docs/SPEC.md: the value of the agent to a property owner (in plain language), and 2-3 key requirements with acceptance criteria.
4. Write docs/ARCHITECTURE.md: Mermaid diagram, data pipeline, storage, alerting, deployment, and a "how this scales" section.
5. Red-team your own design. Attack it: what breaks with 100 drones, 10k frames/day, a day-long video, LLM outage, timezone/midnight bugs, false merges of look-alike vehicles, alert spam. List fixes or accepted risks.
6. Propose 5-7 vertical slices in build order, each with acceptance tests and a time estimate. The total must fit the time remaining until 10:00 IST on 19 Dec 2026. Mark clearly what is CUT and why.
7. Tell me which one or two ideas make this submission different from a generic "detect truck, raise alert" prototype, and which idea is weakest and should be dropped.
8. Append this planning exchange to docs/PROMPT_LOG.md. Stop and wait for my approval.
