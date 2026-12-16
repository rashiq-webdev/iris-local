# Action timeline, replay and latency benchmark

- `jarvis_core/timeline.py` records one JSON line per request in `<data root>/timeline.jsonl`: request id, channel,
  outcome and per-stage offsets/durations (monotonic clock). Stages: received, routing, model (the whole model
  run, which includes its tool calls; first-token time is not observable through the agent API), tool_dispatch
  (decision and any approval wait), tool_run, answer.
- Stored: tool name, risk tier, ok/failed, durations. Never stored: prompts, replies, tool arguments, errors,
  screen contents. Unknown fields are dropped; names must match `[A-Za-z0-9_.-]{1,64}`.
- Limits: 512 KB file (oldest entries dropped), 14 days, 64 events per request. On by default (tiny, durations
  only); `IRIS_TIMELINE=0` turns it off. Errors inside the timeline are swallowed.
- Replay: `python assistant.py --replay [id|latest]` or `python -m jarvis_core.timeline [id]`.
- Benchmark: `python scripts/bench_request_latency.py [--runs N]` (router in dry-run; model request only if Ollama
  is already running on 127.0.0.1:11436; never starts it).
