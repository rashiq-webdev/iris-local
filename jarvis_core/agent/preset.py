"""One settings preset that turns the whole Intelligence 2.0 stack on (docs/intelligence/ENABLE_INTELLIGENCE_2.md).

NOT applied by default and nothing in the application imports this module: it is data plus one helper the owner can call
(or copy by hand). Every key is an existing settings flag; each one still has its own off switch.
"""

PRESET = {
    "agent_loop": True,       # complex requests run as a persistent, resumable agent task (approvals in the AI workspace)
    "tool_index": True,       # rules + capability retrieval picks the tools offered for a request or a step
    "memory_v2": True,        # budgeted context, rolling summary, scoped memory
    "brain_roles": True,      # orchestrator.route picks the local model by role and fits its context to the GPU
}


def apply(settings=None, save=None):
    """The settings with the preset on top. `save` (state.save_settings) is called with just the preset when given."""
    if save is not None:
        save(dict(PRESET))
    return {**(settings or {}), **PRESET}
