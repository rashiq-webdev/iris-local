"""Intelligence evaluation lab (Intelligence 2.0, M8 / Phase 9).

Reproducible, model-agnostic measurement of what an agent really did: tasks (eval/tasks/*.json) run in a throwaway
sandbox against real tool implementations (or the broker's dry run for desktop/Android), and every number is computed
from the recorded tool calls and the sandbox state afterwards, never from what the agent said it did.

    task.py       Task format, loading, validation, the held-out freeze hash
    sandbox.py    Throwaway sandbox, sandbox tools, the real Broker in front of them, call recording
    trace.py      ToolCall / Trace records (what adapters return)
    checks.py     Deterministic outcome checks on sandbox state and trace
    claims.py     Deterministic claim checker (hallucination proxy) and its limits
    metrics.py    Aggregates, Wilson intervals, paired comparison
    adapters.py   baseline (today's OpenJarvis path), upgraded (loop lane, stub until it lands), scripted (self-tests)
    resources.py  Peak RAM / VRAM sampling (None, never 0, when unavailable)
    runner.py     Runs tasks, builds the result file
    report.py     Markdown report and comparison

See docs/intelligence/EVAL_LAB.md. Entry point: scripts/eval_intelligence.py.
"""
