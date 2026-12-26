"""Structured tool definitions with argument validation and risk tiers.

Risk tiers, enforced by broker.Broker outside the model:
  read           inspection only; allowed in every mode, including unattended jobs
  routine        reversible, user-requested actions; assistant and advanced modes
  consequential  needs trusted confirmation showing the real arguments
  advanced       advanced mode only, and always needs trusted confirmation
A tool may compute its tier from the actual arguments (for example, writing to
an existing file is consequential while creating a new one is routine).
"""
from dataclasses import dataclass, field
import contextlib
import json
from typing import Any, Callable

from . import state
from .branding import ASSISTANT_NAME

RISKS = ("read", "routine", "consequential", "advanced")
_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list}


@dataclass
class Assessment:
    risk: str
    summary: str
    grant: str | None = None
    acts_on: dict | None = None  # what a numbered control is ({"target": its label, "link": where it leads}), for action_gate


@dataclass
class ToolDef:
    name: str
    description: str
    handler: Callable[..., Any]
    properties: dict = field(default_factory=dict)
    required: tuple = ()
    risk: str | Callable[[dict], Assessment] = "read"
    groups: tuple = ()
    timeout: float = 30.0

    def assess(self, args):
        from . import sessions

        remote = sessions.assess(self, args) if sessions.delegate(self.name) else None
        if remote is not None:  # judged on the desktop where it will run...
            result = self._at_least_local(remote, args)
        elif callable(self.risk):
            result = self.risk(args)
        else:
            result = Assessment(self.risk, f"{self.name} {state.mask(args)}")
        if result.risk not in RISKS:
            raise ValueError(f"Unknown risk tier for {self.name}")
        return result

    def _at_least_local(self, remote, args):
        """...but never lower than this server's own judgement (v2 2.2, H2): a helper answers for another account,
        and a process in that account can sign as its helper, so its "read" must not skip an approval. When the
        server can't judge (the window is on the other desktop), it counts as consequential."""
        if remote.risk not in RISKS:
            raise ValueError(f"Unknown risk tier for {self.name}")
        if callable(self.risk):
            try:
                local = self.risk(args)
            except (LookupError, OSError, ValueError, RuntimeError):
                local = Assessment("consequential", remote.summary)
        else:
            local = Assessment(self.risk, remote.summary)
        if RISKS.index(remote.risk) >= RISKS.index(local.risk):
            return remote
        return Assessment(local.risk, remote.summary, local.grant)

    def schema(self):
        return {"type": "object", "properties": self.properties,
                "required": list(self.required), "additionalProperties": False}


def validate(tool, args):
    """Reject anything that does not match the declared schema exactly."""
    if not isinstance(args, dict):
        raise ValueError("Arguments must be a JSON object")
    unknown = set(args) - set(tool.properties)
    if unknown:
        raise ValueError(f"Unexpected arguments: {', '.join(sorted(unknown))}")
    for name in tool.required:
        if name not in args or args[name] in ("", None):
            raise ValueError(f"Missing required argument: {name}")
    for name, value in args.items():
        spec = tool.properties[name]
        expected = _TYPES.get(spec.get("type", "string"), object)
        if isinstance(value, bool) and spec.get("type") in {"integer", "number"}:
            raise ValueError(f"{name} must be a number")
        if not isinstance(value, expected):
            raise ValueError(f"{name} must be of type {spec.get('type')}")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"{name} must be one of {', '.join(map(str, spec['enum']))}")
        if isinstance(value, str):
            if len(value) > spec.get("maxLength", 4000):
                raise ValueError(f"{name} is too long")
            if any(ord(char) < 32 and char not in "\n\t" for char in value):
                raise ValueError(f"{name} contains control characters")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in spec and value < spec["minimum"] or "maximum" in spec and value > spec["maximum"]:
                raise ValueError(f"{name} is outside the allowed range")
        if isinstance(value, list):
            if len(value) > spec.get("maxItems", 50) or not all(isinstance(item, str) for item in value):
                raise ValueError(f"{name} must be a short list of strings")
    return args


def to_openjarvis(tool, broker):
    """Adapt a ToolDef to the installed OpenJarvis BaseTool interface."""
    from openjarvis.core.types import ToolResult
    from openjarvis.tools._stubs import BaseTool, ToolSpec

    class Adapter(BaseTool):
        tool_id = tool.name
        is_local = True

        @property
        def spec(self):
            return ToolSpec(name=tool.name, description=tool.description, parameters=tool.schema(),
                            category=(tool.groups or ("general",))[0], timeout_seconds=tool.timeout)

        def execute(self, **params):
            # The broker already approved these exact arguments in before_tool_call.
            # Re-check pause and approval here so an emergency stop between
            # approval and execution still prevents the action.
            if state.paused():
                return ToolResult(tool_name=tool.name, content=f"{ASSISTANT_NAME} is paused.", success=False)
            token = getattr(broker, "cancel", None)
            state.bind_request(token if isinstance(token, state.CancelToken) else None)
            if state.turn_cancelled():
                return ToolResult(tool_name=tool.name, content="You stopped this request.", success=False)
            if not broker.consume_approval(tool.name, params):
                return ToolResult(tool_name=tool.name, content="Call was not approved by the broker.", success=False)
            planned = broker.dry_run_text(tool.name, params) if getattr(broker, "dry_run", False) is True else None
            if planned is not None:  # a dry run: say what would happen, do nothing
                broker.emit("done", tool.name, "dry run")
                return ToolResult(tool_name=tool.name, content=planned, success=True)
            broker.emit("running", tool.name)
            from . import timeline

            timeline.begin_stage("tool_run")
            try:
                from . import sessions

                # Screen and desktop tools run in the Windows account that's on screen (see sessions.py).
                from . import act_modes

                mode = getattr(broker, "act_mode", None)  # the mode the broker decided on (act_modes.py); None: live settings
                with act_modes.scope(mode) if mode else contextlib.nullcontext():
                    result = sessions.run(tool, params) if sessions.delegate(tool.name) else tool.handler(**params)
            except (OSError, ValueError, RuntimeError, LookupError, TimeoutError) as error:
                state.audit("tool", "error", {"tool": tool.name, "error": str(error)})
                timeline.end_stage("tool_run", tool=tool.name, ok=False)
                broker.emit("failed", tool.name, str(error)[:200])
                return ToolResult(tool_name=tool.name, content=f"Error: {error}", success=False)
            ok = not (isinstance(result, dict) and result.get("ok") is False)
            state.audit("tool", "done" if ok else "failed", {"tool": tool.name})
            timeline.end_stage("tool_run", tool=tool.name, ok=ok)
            broker.emit("done" if ok else "failed", tool.name)
            text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
            # Keep observations small: the 9B model runs with a 4096-token context.
            if len(text) > 3500:
                text = text[:3500] + " …[truncated]"
            from . import taint

            note = getattr(broker, "note_result", None)
            if callable(note):
                note(tool.name, text, ok)
            return ToolResult(tool_name=tool.name, content=taint.wrap(tool.name, text) if ok else text, success=ok)

    return Adapter()
