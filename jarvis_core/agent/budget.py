"""Bounded task budgets: actions, wall time, tokens and retries (replaces the one fixed 12-turn cap for complex work).

A budget is never unlimited: settings can change a value, but every value is clamped to HARD_MAX.
"""
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class Budget:
    actions: int
    wall_seconds: int
    tokens: int
    retries: int


TABLE = {
    "chat": Budget(actions=0, wall_seconds=120, tokens=4_000, retries=1),
    "instant": Budget(actions=3, wall_seconds=60, tokens=3_000, retries=1),
    "simple": Budget(actions=12, wall_seconds=300, tokens=24_000, retries=2),
    "complex": Budget(actions=60, wall_seconds=1_800, tokens=160_000, retries=4),
}
HARD_MAX = Budget(actions=200, wall_seconds=4 * 3600, tokens=1_000_000, retries=10)
FIELDS = ("actions", "wall_seconds", "tokens", "retries")


def for_complexity(complexity, settings=None):
    """The budget for a class of request; settings key `agent_budget` may hold {complexity: {field: value}}."""
    base = TABLE.get(complexity, TABLE["simple"])
    override = ((settings or {}).get("agent_budget") or {}).get(complexity) or {}
    values = {}
    for field in FIELDS:
        value = override.get(field, getattr(base, field))
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            value = getattr(base, field)
        values[field] = min(value, getattr(HARD_MAX, field))
    return Budget(**values)


class Meter:
    """Spends a Budget. `exhausted()` returns why the task must stop, or None."""

    def __init__(self, budget, clock=time.monotonic):
        self.budget, self.clock = budget, clock
        self.started = clock()
        self.actions = self.tokens = self.retries = 0

    def spend(self, actions=0, tokens=0):
        self.actions += actions
        self.tokens += tokens

    def retry(self):
        """Count a retry; False when none is left (the caller must not retry)."""
        if self.retries >= self.budget.retries:
            return False
        self.retries += 1
        return True

    def elapsed(self):
        return self.clock() - self.started

    def exhausted(self):
        if self.actions > self.budget.actions:
            return "action budget used up"
        if self.tokens > self.budget.tokens:
            return "token budget used up"
        if self.elapsed() > self.budget.wall_seconds:
            return "time budget used up"
        return None

    def snapshot(self):
        return {"actions": self.actions, "tokens": self.tokens, "retries": self.retries,
                "elapsed": round(self.elapsed(), 1), "budget": vars(self.budget)}
