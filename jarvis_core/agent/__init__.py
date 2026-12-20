"""Intelligence 2.0 agent core: planner, budgets, verifier and loop guard (docs/intelligence/INTELLIGENCE_2_AUDIT.md).

Nothing in this package calls a model or a tool by itself. It holds the contracts and the deterministic checks that
the agent loop, the task engine and the UI share. The permission broker stays the only gate for tool calls.
"""
