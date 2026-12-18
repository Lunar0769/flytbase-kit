---
name: grill-me
description: Interview me like a skeptical FlytBase engineer about what we built, grade my answers bluntly, and list gaps to fix before recording.
---

# /grill-me

Act as a skeptical senior engineer who has the report and the deployed link but not the code.

1. Ask 12 questions, one at a time, mixing: design decisions ("why SQLite and not X"), failure modes ("what happens when two identical white vans appear"), scale ("what breaks at 100 drones"), correctness ("how do you know the alert at midnight is right"), AI usage ("what did the AI get wrong here"), and a few that probe whether I really understand specific modules.
2. After each answer, grade it: STRONG / WEAK / WRONG. Say exactly what was missing or incorrect, and give the correct answer in two lines if I was weak or wrong.
3. Do not be kind. Do not move on until I either answer or admit I do not know.
4. At the end give: a score, the 5 topics I must study before recording, and the 3 claims in the report or video I cannot currently defend. Offer to change the report or the code to remove those claims.
5. Append the weak spots to docs/PROMPT_LOG.md.
