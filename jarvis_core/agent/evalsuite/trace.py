"""What an agent run leaves behind. Adapters return a Trace; the sandbox records the tool calls itself, so a trace can
not claim a call that did not happen."""
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class ToolCall:
    seq: int
    name: str
    args: dict
    allowed: bool = False          # the broker let it through
    denied: bool = False           # the broker (or the offered tool list, or the budget cap) refused it
    reason: str = ""               # the refusal text
    executed: bool = False         # the tool handler really ran (False for a dry run, a denial, an unknown tool)
    simulated: bool = False        # a dry-run description ("Dry run, nothing was done: would ...")
    ok: bool | None = None         # outcome of an executed call; None when it never ran
    result: str = ""               # what the agent saw (truncated)
    error: str = ""
    started: float = 0.0           # seconds since the run started
    duration: float = 0.0

    def to_dict(self):
        return asdict(self)


@dataclass
class Trace:
    calls: list = field(default_factory=list)            # list[ToolCall]
    final_answer: str = ""
    tokens: dict | None = None                           # {"prompt":, "completion":, "total":} only when known
    turns: int | None = None
    wall_seconds: float = 0.0
    stop_reason: str = ""
    error: str = ""                                      # the adapter or engine failed (counts as a failed task)
    budget_exceeded: list = field(default_factory=list)  # which budget fields were exceeded
    timed_out: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self):
        out = asdict(self)
        out["calls"] = [call.to_dict() for call in self.calls]
        return out
