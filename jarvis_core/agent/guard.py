"""Loop, repeat and duplicate-side-effect protection for the agent loop.

before() is asked first for every call the model wants to make:
    allow      run it
    duplicate  an identical side-effecting call already succeeded: return its stored result, do not run it again
    blocked    the same call already failed `max_failures` times, or the broker denied it: never again (a denial is
               final: the loop must not try another tool to get around it, see mark_denied)
    loop       the last calls repeat a cycle (A,B,A,B,...): stop and replan
after() records what happened. Keys are the tool name plus canonical JSON arguments, so argument order is irrelevant.
"""
import hashlib
import json


def key(tool, args):
    blob = json.dumps(args or {}, sort_keys=True, separators=(",", ":"), default=str)
    return f"{tool}:{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:16]}"


class Guard:
    def __init__(self, max_failures=2, cycle_repeats=3, window=24):
        self.max_failures, self.cycle_repeats, self.window = max_failures, cycle_repeats, window
        self.done = {}        # key -> stored result of a successful side-effecting call
        self.failures = {}    # key -> count
        self.denied = set()   # keys the broker refused
        self.denied_tools = {}  # tool -> reason, for the alternative-tool check
        self.recent = []

    def before(self, tool, args, side_effect=False):
        k = key(tool, args)
        if k in self.denied:
            return "blocked", "this call was denied; it is not retried or done another way"
        if self.failures.get(k, 0) >= self.max_failures:
            return "blocked", f"failed {self.failures[k]} times with the same arguments"
        if side_effect and k in self.done:
            return "duplicate", self.done[k]
        if self._cycling(k):
            return "loop", "the same calls keep repeating"
        return "allow", ""

    def after(self, tool, args, ok, result="", side_effect=False):
        k = key(tool, args)
        self.recent = (self.recent + [k])[-self.window:]
        if ok:
            self.failures.pop(k, None)
            if side_effect:
                self.done[k] = result
        else:
            self.failures[k] = self.failures.get(k, 0) + 1

    def mark_denied(self, tool, args, reason=""):
        self.denied.add(key(tool, args))
        self.denied_tools[tool] = reason

    def tool_denied(self, tool):
        """True when this tool was already denied in this task: an 'alternative' must not be a way around it."""
        return tool in self.denied_tools

    def _cycling(self, k):
        """Would adding k make a pattern of length 1..4 repeat `cycle_repeats` times in a row at the end?"""
        seq = self.recent + [k]
        for size in range(1, 5):
            need = size * self.cycle_repeats
            if len(seq) >= need:
                tail = seq[-need:]
                if all(tail[i] == tail[i % size] for i in range(need)):
                    return True
        return False
