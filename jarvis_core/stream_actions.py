"""Streaming action execution, safe MVP (parity row 9; flag "stream_actions", default off).

A planner that writes one tool call per line can have each action started while it is still writing the next. This
module is a library only: the default runtime path does not use it (see docs/product/FAST_DECISIONS.md for what the
runtime still lacks). The idea of ordering/duplicate protection for streamed chunks is from Freefall's StreamGuard
(MIT, https://github.com/walidboulanouar/freefall); this code is written for Iris and shares none of its source.

Line format (one per line, everything else is ignored as the planner thinking aloud):

    tool_name {"argument": "value"}

Rules, all strict:
- the name must be a tool the caller offered, the arguments one JSON object that passes tooling.validate;
- a line that looks like a call but is invalid stops the turn (later steps may depend on it);
- sizes are capped (line, whole reply, number of actions);
- each line runs exactly once: chunks carry their offset, repeats are dropped, a gap waits, a retried attempt that
  disagrees with what already ran stops the turn ("diverged");
- every action goes through the Broker (approval, dry run, emergency stop, audit) before it runs; a denial or a
  failed action stops the turn;
- cancelling the CancelToken stops dispatch at once: queued actions are discarded.
"""
import json
import queue
import re
import threading
from dataclasses import dataclass, field

from .tooling import validate

MAX_LINE = 4000
MAX_REPLY = 32000
MAX_ACTIONS = 12  # same order as the runtime's MAX_TURNS
MAX_PENDING_CHUNKS = 256
CALL_START = re.compile(r"^([a-z][a-z0-9_]{0,63})\s+\{")  # looks like a call: it must then be a complete valid one


class StreamError(ValueError):
    """The planner's text broke a rule. `calls` are the valid calls that came before the bad line, in order."""

    def __init__(self, message, calls=()):
        super().__init__(message)
        self.calls = list(calls)


@dataclass(frozen=True)
class Delta:
    """A chunk of the planner's reply with its position, so repeats and reordering can be told apart."""
    text: str
    offset: int
    attempt: int = 0


class StreamGuard:
    """Turns possibly repeated, reordered or restarted chunks back into the reply's text, in order and once.
    Plain str chunks have no position and pass straight through (a model may repeat a line on purpose)."""

    def __init__(self):
        self.text = ""  # what was passed on
        self.attempt = 0
        self._got = ""  # this attempt's text, contiguous from offset 0
        self._pending = {}  # offset -> text, waiting for a gap
        self.repeats = 0
        self.diverged = None  # the reason the stream can no longer be trusted

    def _stop(self, why):
        self.diverged = why
        return ""

    def feed(self, chunk):
        if self.diverged is not None:
            return ""
        if not isinstance(chunk, Delta):
            self._got += str(chunk)
            return self._emit()
        if chunk.attempt < self.attempt:
            self.repeats += 1  # a late chunk of an attempt that was replaced
            return ""
        if chunk.attempt > self.attempt:
            self.attempt, self._got = chunk.attempt, ""
            self._pending.clear()
        if chunk.offset < 0:
            return self._stop("a chunk with a negative offset")
        offset, text = chunk.offset, chunk.text
        have = len(self._got)
        if offset > have:  # ahead of a gap: wait
            if self._pending.get(offset, text) != text:
                return self._stop("the same part of the reply arrived with different text")
            if offset in self._pending:
                self.repeats += 1
            elif len(self._pending) >= MAX_PENDING_CHUNKS:
                return self._stop("too many chunks out of order")
            else:
                self._pending[offset] = text
            return ""
        overlap = self._got[offset:offset + len(text)]
        if text[:len(overlap)] != overlap:
            return self._stop("the same part of the reply arrived with different text")
        if offset + len(text) <= have:
            self.repeats += 1
            return ""
        self._got += text[have - offset:]
        while self._pending:  # a gap may now be filled
            ready = [o for o in self._pending if o <= len(self._got)]
            if not ready:
                break
            o = min(ready)
            piece = self._pending.pop(o)
            known = self._got[o:o + len(piece)]
            if piece[:len(known)] != known:
                return self._stop("the same part of the reply arrived with different text")
            self._got += piece[len(self._got) - o:]
        return self._emit()

    def _emit(self):
        """The part of this attempt beyond what was already passed on, if this attempt agrees with all of it."""
        done = len(self.text)
        if len(self._got) <= done:
            if self.text[:len(self._got)] != self._got:
                return self._stop("the planner started over with different lines")
            return ""
        if self._got[:done] != self.text:
            return self._stop("the planner started over with different lines")
        new = self._got[done:]
        self.text = self._got
        return new


@dataclass(frozen=True)
class ParsedCall:
    name: str
    args: dict
    index: int  # which call of the reply this is (0, 1, ...): the exactly-once key


class LineParser:
    """Complete lines in, validated tool calls out. A partial last line is held until its newline (or finish())."""

    def __init__(self, tools):
        self.tools = {tool.name: tool for tool in tools}
        self._buffer = ""
        self._total = 0
        self._count = 0
        self.ignored = 0  # prose lines

    def feed(self, text):
        self._total += len(text)
        if self._total > MAX_REPLY:
            raise StreamError("the planner's reply is too long")
        self._buffer += text
        calls = []
        try:
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                call = self._line(line)
                if call:
                    calls.append(call)
            if len(self._buffer) > MAX_LINE:
                raise ValueError("a line is too long")
        except ValueError as error:
            raise StreamError(str(error), calls) from error
        return calls

    def finish(self):
        """The stream ended: a last line without a newline counts only if it is a complete valid call."""
        line, self._buffer = self._buffer, ""
        call = self._line(line)
        return [call] if call else []

    def _line(self, line):
        line = line.strip()
        if not line:
            return None
        if len(line) > MAX_LINE:
            raise ValueError("a line is too long")
        found = CALL_START.match(line)
        if not found:
            self.ignored += 1
            return None
        name = found.group(1)
        tool = self.tools.get(name)
        if tool is None:
            raise ValueError(f"unknown tool {name}")
        try:
            args = json.loads(line[found.end() - 1:])
        except ValueError as error:
            raise ValueError(f"{name}: the arguments are not valid JSON") from error
        validate(tool, args)  # ValueError for anything the schema does not allow
        if self._count >= MAX_ACTIONS:
            raise ValueError("too many actions in one reply")
        self._count += 1
        return ParsedCall(name, args, self._count - 1)


@dataclass
class TurnResult:
    status: str = "running"  # done | cancelled | diverged | invalid | denied | failed
    reason: str = ""
    dispatched: list = field(default_factory=list)  # (name, args, ok, content)


def default_runner(tool, args, broker):
    """Run one approved call exactly as the runtime's tool adapter would."""
    from .tooling import to_openjarvis

    result = to_openjarvis(tool, broker).execute(**args)
    return result.success, result.content


class StreamRunner:
    """Feed it the planner's chunks as they arrive; a worker thread dispatches each complete call in order, so the
    model keeps generating while earlier actions run. close() ends the stream and returns the TurnResult."""

    def __init__(self, tools, broker, cancel=None, runner=None):
        self.tools = {tool.name: tool for tool in tools}
        self.broker, self.cancel = broker, cancel
        self._run = runner or default_runner
        self.guard, self.parser = StreamGuard(), LineParser(tools)
        self.result = TurnResult()
        self._queue = queue.Queue()
        self._seen = set()  # indexes already queued: exactly once
        self._stop = threading.Event()  # hard: queued actions are discarded
        self._closed = threading.Event()  # soft: no more input is taken, queued valid actions still run
        self._worker = threading.Thread(target=self._work, daemon=True)
        self._worker.start()

    def _halt(self, status, reason):
        if self.result.status == "running":
            self.result.status, self.result.reason = status, reason
        self._stop.set()

    def _soft_halt(self, status, reason):
        if self.result.status == "running":
            self.result.status, self.result.reason = status, reason
        self._closed.set()

    def _cancelled(self):
        return bool(self.cancel is not None and self.cancel.cancelled)

    def feed(self, chunk):
        """One chunk of the reply (a Delta or plain text). Returns False once the turn has stopped."""
        if self._stop.is_set() or self._closed.is_set():
            return False
        if self._cancelled():
            self._halt("cancelled", "you stopped this request")
            return False
        text = self.guard.feed(chunk)
        if self.guard.diverged:
            self._halt("diverged", self.guard.diverged)
            return False
        try:
            self._enqueue(self.parser.feed(text))
        except StreamError as error:
            self._enqueue(error.calls)  # what came before the bad line is still a valid plan prefix
            self._soft_halt("invalid", str(error))
            return False
        return True

    def _enqueue(self, calls):
        for call in calls:
            if call.index not in self._seen:
                self._seen.add(call.index)
                self._queue.put(call)

    def _work(self):
        while True:
            call = self._queue.get()
            if call is None:
                return
            if self._stop.is_set() or self._cancelled():
                if self._cancelled():
                    self._halt("cancelled", "you stopped this request")
                continue  # discard: nothing queued runs after a stop
            tool = self.tools[call.name]
            if not self.broker.before_tool_call(call.name, call.args):
                self.result.dispatched.append((call.name, call.args, False, "Denied: " + str(self.broker.last_denial)))
                self._halt("denied", str(self.broker.last_denial))
                continue
            if self._cancelled():  # Stop pressed while the approval was open
                self._halt("cancelled", "you stopped this request")
                continue
            try:
                ok, content = self._run(tool, call.args, self.broker)
            except Exception as error:  # noqa: BLE001 - a tool crash ends the turn, it must not kill the worker
                ok, content = False, f"Error: {error}"
            self.result.dispatched.append((call.name, call.args, bool(ok), str(content)[:500]))
            if not ok:
                self._halt("failed", str(content)[:200])

    def close(self, completed=True):
        """The model stopped writing. Queued actions finish unless the turn has stopped; returns the TurnResult."""
        if completed and not (self._stop.is_set() or self._closed.is_set() or self._cancelled()):
            try:
                self._enqueue(self.parser.finish())
            except StreamError as error:
                self._soft_halt("invalid", str(error))
        elif not completed:
            self._soft_halt("failed", "the planner's stream broke")
        self._queue.put(None)
        self._worker.join()
        if self._cancelled() and self.result.status == "running":
            self._halt("cancelled", "you stopped this request")
        if self.result.status == "running":
            self.result.status = "done"
        return self.result
