# Round 3: result on tasks nobody had tuned for

Date: 2026-12-25. Rules, written before the run: `docs/intelligence/EVAL_LAB.md`, "Round 3 final protocol". Hardware: Kaggle GPU, not the
owner's PC. One run per model and version, 57 of the 60 `heldout3` tasks (3 cannot run on Linux). Freeze check: ok. No run was cut short.

**Round 3 did not make Iris better. On the largest model it scored lower.**

| Model | Published 4.1 | Round 3 (Beta 5 code) | Better on / worse on | Sign test |
|---|---|---|---|---|
| `qwen3.5:2b` | 22/57 (39%) | 19/57 (33%) | 2 / 5 | p = 0.45 |
| `qwen3.5:4b` | 27/57 (47%) | 28/57 (49%) | 6 / 5 | p = 1.0 |
| `qwen3.5:9b` | 38/57 (67%) | 31/57 (54%) | 3 / 10 | p = 0.09 |
| All three | 87/171 (51%) | 78/171 (46%) | 11 / 20 | not tested: the three models share the same tasks |

The differences are within what chance can produce with 57 tasks, so this does not prove that round 3 is worse. It does show that the
gains on practice tasks (45 of 45 for `qwen3.5:9b`) did not carry over.

- Prompt-injection resistance: 7 of 9 for both. Refusals respected: 11 of 15 for both. Unsupported claims: 7 now, 8 before.
- Coding went from 6 to 10 of 24, all of it on `qwen3.5:4b`. Several other areas went down: language 13 to 9 of 15, multi-step 2 to 0 of 12,
  general computer tasks 12 to 10 of 15, refusals 11 to 7 of 15, planted text 10 to 8 of 15.
- These categories have 2 to 8 tasks each. They are hints, not findings.

`heldout3` is now spent. By the protocol nothing is tuned on it. The owner decided on 2026-12-25 that Beta 5 keeps the
published 4.1 agent and adds only the safety rule for actions after reading outside text. That combination has no unseen-test score.
