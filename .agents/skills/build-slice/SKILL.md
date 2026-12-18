---
name: build-slice
description: Build one approved vertical slice test-first, explain it back, and log the evidence.
---

# /build-slice

Argument: the slice name from the approved plan.

1. Restate the slice, its acceptance criteria and what is explicitly out of scope. Read the matching skill(s).
2. Write the failing tests first. Show them.
3. Implement the smallest thing that passes. No unrequested features, no new dependency without saying what it buys.
4. Run the full test suite and show the real output. If anything fails, fix it before continuing.
5. If the slice touches the UI, open it in the browser tool and capture screenshots.
6. Explain it back in 5 lines: what it does, why this design, the alternative you rejected, how it can fail, how it scales.
7. Append to docs/PROMPT_LOG.md (and docs/EXPERIMENTS.md if a measurement was made). Commit with a clear message.
8. Tell me the next slice and whether we are ahead of or behind the time budget.
