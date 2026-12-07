"""Count ToolDef registrations at runtime, by group. Run with a throwaway LOCALAPPDATA (the script sets one)."""
import os, sys, tempfile, collections
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="toolcount_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis_core import runtime, security_lab, mcp_client

tools = runtime.all_tools(lambda *a, **k: None)
mcp = [t for t in tools if t.name.startswith("mcp_")]
builtin = [t for t in tools if t not in mcp]
print("all_tools total:", len(tools), "| built-in:", len(builtin), "| mcp-dynamic:", len(mcp))
print("unique built-in names:", len({t.name for t in builtin}))
groups = collections.Counter()
for t in builtin:
    for g in (t.groups or ("(none)",)):
        groups[g] += 1
print("by first group:")
first = collections.Counter((t.groups[0] if t.groups else "(none)") for t in builtin)
for g, n in sorted(first.items()):
    print(f"  {g}: {n}")
print("membership by any group (a tool may be in several):")
for g, n in sorted(groups.items()):
    print(f"  {g}: {n}")
import inspect
print("security_lab fixture ToolDefs (separate, not in all_tools):",
      len([l for l in inspect.getsource(security_lab).splitlines() if l.strip().startswith("ToolDef(")]))
