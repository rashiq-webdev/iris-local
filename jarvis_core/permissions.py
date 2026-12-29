"""One permission check for everything Iris can be told to do (Iris 2.0 milestone 3.3, finding M7).

Two kinds of request reach Iris:

1. A request to the assistant (chat, voice, the phone's brain). The model picks tools; every tool call goes through
   broker.Broker.decide, which uses `tool_decision` below for its rules (risk tier x mode x channel x grants).
2. A direct action from a screen the user is looking at (the HUD, the phone app, Iris Desktop): send to Claude,
   unlock the PC, change the mode, forget a note... Each one is named in ACTIONS and its route calls `authorize`
   before doing anything. ROUTES lists every POST route of the server; a test fails if a route is missing from it,
   or if an action route doesn't go through `authorize`, so a new route can't skip the check.

A rule that reads the request body fails CLOSED: a missing or unreadable key never selects the weaker branch (no
confirmation, not this PC only, allowed while paused). "Allowed while paused" and "no confirmation needed" are decided by an
explicit value (`is False`, `== "cancel"`), never by "anything but the risky value". web.check refuses a body it cannot read
as a JSON object (415 / 413 / 400) before any rule runs. tests/test_body_authorization.py enforces this for every rule.

Rules for a direct action (all enforced here, audited with the caller):
- paused: during an emergency stop only actions that stop Iris or take permissions away go ahead;
- safe mode: actions that drive the PC or coding agents are refused;
- confirm: the screen must have shown the user what will happen and sent `confirmed: true`;
- this PC only: some settings change only from the PC itself (Iris Desktop or the HUD at the PC), never over
  Tailscale or from a paired phone (device scope);
- remote web sessions: a browser signed in with the call PIN from another device has no device, so it has one shared grant
  set of its own (setting remote_web_grants, "assistant" unless the owner adds more at this PC), and none at all while
  the owner has turned PIN sign-in from other devices off (remote_pin_sign_in);
- device grants (Iris Connect C1): a request from a paired device needs that device's grant for the capability the
  action uses (app_devices.CAPABILITIES). Stopping Iris or taking access away never needs a grant.
"""
from dataclasses import dataclass
from typing import Callable

from . import state, strict_local
from .branding import ASSISTANT_NAME


@dataclass(frozen=True)
class Rule:
    """confirm / while_paused may be a bool or a function of the request data."""
    confirm: bool | Callable[[dict], bool] = False
    while_paused: bool | Callable[[dict], bool] = False
    in_safe_mode: bool = True
    this_pc_only: bool | Callable[[dict], bool] = False
    capability: str | Callable[[dict], str | None] | None = None  # the device grant this action uses
    not_by_pin: Callable[[dict], bool] | None = None  # never by someone who only knows the PIN (see only_pin)

    def reads_data(self):
        """Whether the rule looks at the request (a function of it, or a confirmation, which is read from it)."""
        return any(callable(value) or (name == "confirm" and value) for name, value in
                   (("confirm", self.confirm), ("while_paused", self.while_paused), ("this_pc_only", self.this_pc_only),
                    ("capability", self.capability), ("not_by_pin", self.not_by_pin)))

    def needs_capability(self, data):
        return self.capability(data) if callable(self.capability) else self.capability

    def needs_this_pc(self, data):
        return bool(self.this_pc_only(data) if callable(self.this_pc_only) else self.this_pc_only)

    def needs_confirm(self, data):
        return self.confirm(data) if callable(self.confirm) else self.confirm

    def allowed_paused(self, data):
        return self.while_paused(data) if callable(self.while_paused) else self.while_paused


@dataclass(frozen=True)
class Caller:
    channel: str = "web"          # "desktop" (Iris Desktop), "phone" (paired app), "web" (HUD / call page)
    device: str = ""              # the paired device id, when there is one
    this_pc: bool = False         # the request comes from this PC itself (not Tailscale, not another machine)
    unpaired: bool = False        # sent a device key that names no paired device: every action is refused


def _says_yes(data):
    """A PIN can be watched or guessed; a yes to a risky action needs this PC or a paired device. Saying no is always fine."""
    return data.get("allow") is not False


def _says_yes_to_an_agent(data):
    """The same for a Claude Code or Codex prompt. Only a plain no is a no: picking an answer also tells it to go on."""
    return "answers" in data or data.get("decision") not in ("deny", "no", "reject", "keep")


def _control_capability(data):
    """Stopping or reducing what Iris can do needs no grant; everything else on /control is the assistant's."""
    return None if _control_paused(data) and data.get("action") != "resume" else "assistant"


def _control_paused(data):
    """/control actions that still work during an emergency stop: only ones that stop Iris or reduce what it can
    do (unlock, switch account, wider cloud access and media keys wait for Resume)."""
    action = str(data.get("action", ""))
    if action in {"cancel", "pause", "resume", "lock", "keep_awake_off", "brain_local", "wake_set"}:
        return True
    if action == "brain_set":
        return str(data.get("target", "")) == "local"
    if action == "scope_set":
        return data.get("scope") == "safe"
    return False


_CAREFUL_MODES = ("background", "guide", "dry_run")  # act modes that never use the real pointer: no confirmation needed
ACTIONS = {
    # Coding agents and the PC (these drive things: refused in safe mode, always confirmed)
    "claude.start": Rule(confirm=True, in_safe_mode=False, capability="agents"),
    "claude.send": Rule(confirm=True, in_safe_mode=False, capability="agents"),
    "codex.send": Rule(confirm=True, in_safe_mode=False, capability="agents"),
    "agent.answer": Rule(while_paused=lambda data: data.get("decision") in ("deny", "no", "reject"),
                         capability="agents", not_by_pin=_says_yes_to_an_agent),
    "screen.input": Rule(in_safe_mode=False, capability="screen.input"),
    "pc.unlock": Rule(confirm=True, capability="pc.power"),
    "pc.switch": Rule(confirm=True, capability="pc.power"),
    "dev.stop": Rule(confirm=True, while_paused=True),
    # Iris's own requests and approvals
    "approval.answer": Rule(while_paused=True, capability="assistant", not_by_pin=_says_yes),
    "request.stop": Rule(while_paused=True),
    "control": Rule(confirm=lambda data: data.get("action") == "scope_set" and data.get("scope") == "all",
                    while_paused=_control_paused, capability=_control_capability),
    "task.cancel": Rule(while_paused=True),
    "task.answer": Rule(while_paused=lambda data: data.get("allow") is False, capability="assistant", not_by_pin=_says_yes),
    # The AI workspace (jarvis_server/agent_api.py). Stop and approval reuse task.cancel / task.answer, choosing a brain
    # reuses models.brains. Pausing only stops work, so it works during an emergency stop; resume and retry do not.
    "agent.pause": Rule(while_paused=True, capability="assistant"),
    "agent.resume": Rule(capability="assistant"),
    "agent.retry": Rule(capability="assistant"),
    # The agent_loop switch: ON (autonomous work) needs this PC; OFF only reduces what Iris does, so a paired phone may, also
    # while paused. Fail closed: only an explicit {"on": false} counts as off.
    "settings.agent_loop": Rule(this_pc_only=lambda data: data.get("on") is not False,
                                while_paused=lambda data: data.get("on") is False, capability="assistant"),
    # Settings: only from this PC; widening access waits for Resume
    "settings.mode": Rule(confirm=lambda data: data.get("mode") == "advanced", this_pc_only=True,
                          while_paused=lambda data: data.get("mode") == "safe"),
    "settings.grants": Rule(this_pc_only=True, while_paused=lambda data: data.get("adds") is False),
    # Strict local-only mode (docs/intelligence/LOCAL_ONLY.md): turning it ON only reduces what Iris can do, so this PC
    # or a paired phone with the assistant grant may, even while paused. Turning it OFF: this PC only, confirmed,
    # and not while paused.
    "settings.local_only": Rule(this_pc_only=lambda data: data.get("on") is not True,
                                confirm=lambda data: data.get("on") is not True,
                                while_paused=lambda data: data.get("on") is True, capability="assistant"),
    # Which video worker streams this PC's screen: this PC only, and any engine other than the default needs a confirmation
    # (choosing "auto" is the owner's acceptance of the native worker).
    # The acting mode (jarvis_core/act_modes.py): this PC only; Drive is confirmed, and while paused only a stricter mode.
    "settings.act_mode": Rule(this_pc_only=True, in_safe_mode=False, confirm=lambda data: data.get("act_mode") not in _CAREFUL_MODES,
                              while_paused=lambda data: data.get("act_mode") in _CAREFUL_MODES),
    "settings.video_engine": Rule(this_pc_only=True, in_safe_mode=False, confirm=lambda data: data.get("engine") != "python"),
    # Same for the PC-sound worker (jarvis-audio): this PC only, anything but "python" needs a confirmation.
    "settings.audio_engine": Rule(this_pc_only=True, in_safe_mode=False, confirm=lambda data: data.get("engine") != "python"),
    # Seeing the lock screen and Windows prompts on a paired device (view only): ON needs this PC and a confirmation, OFF
    # (which only removes ability) may come from a paired phone with the assistant grant, also while paused.
    # (Fail closed: only an explicit {"on": false} is treated as "off", so a request whose body the rule could not read is
    # judged as "on".)
    # Installing or repairing the PC's unlock helper: a person at this PC, a confirmation, then Windows' own administrator prompt.
    "settings.unlock_setup": Rule(this_pc_only=True, confirm=True, in_safe_mode=False),
    "settings.unlock_enrol": Rule(this_pc_only=True, confirm=True, in_safe_mode=False),
    "settings.secure_screen": Rule(this_pc_only=lambda data: data.get("on") is not False,
                                   confirm=lambda data: data.get("on") is not False,
                                   while_paused=lambda data: data.get("on") is False, capability="assistant"),
    # Tapping and typing on the lock screen from an enrolled phone: ON needs this PC and a confirmation, OFF (which only removes
    # ability) may come from a paired phone, also while paused.
    "settings.secure_screen_control": Rule(this_pc_only=lambda data: data.get("on") is not False,
                                           confirm=lambda data: data.get("on") is not False,
                                           while_paused=lambda data: data.get("on") is False, capability="assistant"),
    # One signed tap or key from a paired phone (jarvis_core/secure_screen.request_input): never in safe mode, never while paused.
    "screen.secure.input": Rule(in_safe_mode=False, capability="screen.secure.control"),
    "settings.roots": Rule(this_pc_only=True, while_paused=lambda data: data.get("action") == "remove"),
    # The user's own API keys and Claude endpoint (public launch: nothing of the owner's ships). Only from this PC;
    # while paused, keys can only be removed.
    # The custom OpenAI-compatible endpoint (a URL the user supplies; requests and its key go there) is confirmed on the
    # screen when it is set; clearing it is not.
    "settings.keys": Rule(this_pc_only=True, while_paused=lambda data: data.get("action") == "remove",
                          confirm=lambda data: data.get("action") == "custom_endpoint"
                          and bool(str(data.get("url") or "").strip())),
    "devices.revoke": Rule(while_paused=True),
    "models.unload": Rule(while_paused=True),
    # The everyday local model, or warming one up (b03): this PC, or a paired phone with the "models" grant.
    "models.select": Rule(capability="models"),
    # Letting an experimental model use tools (after Iris's own tests passed): only on this PC, and confirmed.
    # Taking the permission away is always allowed, even during an emergency stop.
    # Importing a model file, adopting an Ollama model or registering a local endpoint: this PC only, confirmed.
    "models.import": Rule(this_pc_only=True, in_safe_mode=False,
                          confirm=lambda data: data.get("action") in ("import_gguf", "register_ollama",
                                                                      "register_endpoint", "remove"),
                          while_paused=lambda data: data.get("action") in ("inspect_gguf", "cancel", "remove")),
    # The AI Security Lab loads a model and runs synthetic tests (GPU time, no real tools): this PC only.
    "models.lab": Rule(this_pc_only=True, in_safe_mode=False, while_paused=lambda data: data.get("action") == "cancel"),
    # Choosing which model each brain profile uses, and which profile is active: this PC only, never in safe mode.
    # (It never grants tools: that stays with models.trust.)
    "models.brains": Rule(this_pc_only=True, in_safe_mode=False),
    "models.trust": Rule(this_pc_only=True, confirm=lambda data: data.get("action") in ("grant", "grant_read_only", "reconfirm_unsigned"),
                         in_safe_mode=False, while_paused=lambda data: data.get("action") == "revoke"),
    # Setting up or removing Iris Live (downloads the LiveKit server and Python packages): this PC only, confirmed,
    # never in safe mode. Cancelling is always allowed.
    "live.setup": Rule(this_pc_only=True, in_safe_mode=False,
                       confirm=lambda data: data.get("action") in ("start", "remove"),
                       while_paused=lambda data: data.get("action") == "cancel"),
    # Keyboard/mouse sharing (C11): started only on this PC, never in safe mode; stopping is always allowed.
    "connect.input.start": Rule(this_pc_only=True, in_safe_mode=False),
    "connect.input.ready": Rule(in_safe_mode=False, capability="input_share"),
    "connect.extended_display.start": Rule(this_pc_only=True, in_safe_mode=False),
    "connect.extended_display.stop": Rule(this_pc_only=True, while_paused=True),
    # PC sound on a phone (C13): the phone needs the pc_audio grant; the PC-side switch is this PC only.
    "connect.audio.listen": Rule(capability="pc_audio"),
    "connect.mic.listen": Rule(in_safe_mode=False, capability="pc_mic"),
    # The PC's camera on a phone: its own grant (off by default) and a PC-side switch; never in safe mode.
    "connect.cam.listen": Rule(in_safe_mode=False, capability="pc_cam"),
    "connect.cam.settings": Rule(this_pc_only=True, while_paused=lambda data: data.get("enabled") is False),
    # Talk through this PC: the phone's voice on the PC's speakers; its own grant, off by default.
    "connect.speak": Rule(in_safe_mode=False, capability="pc_speak"),
    "connect.mic.settings": Rule(this_pc_only=True, while_paused=lambda data: data.get("enabled") is False),
    # Talking to Iris uses the same device grant as /turn and /api/v1/chat/stream.
    "live.session": Rule(capability="assistant"),
    "connect.audio.settings": Rule(this_pc_only=True, while_paused=lambda data: data.get("enabled") is False),
    "connect.input.stop": Rule(while_paused=True),
    "models.install": Rule(this_pc_only=True, confirm=True),
    # AI Hub (2026-12-02): downloads and deletions only from this PC; starting a download or deleting is confirmed
    # on the screen (cancelling isn't). Phones get these later with their own grant.
    # AI Hub downloads and deletions: this PC, or a paired phone with the "models" grant (off by default).
    "models.download": Rule(capability="models", confirm=lambda data: data.get("action") in ("start", "retry"),
                            while_paused=lambda data: data.get("action") == "cancel"),  # stopping always works
    "models.delete": Rule(capability="models", confirm=True),
    # AI Hub benchmark + tool-call test (2026-12-02): loads the model on the GPU for about a minute; confirmed.
    "models.benchmark": Rule(capability="models", confirm=True),
    # Help Center: a rating or incorrect-help report kept in a local file; the read-only check needs a click on this PC.
    "help.feedback": Rule(while_paused=True),
    "onboarding.update": Rule(while_paused=True, this_pc_only=True),  # first-run setup state (P3a); this PC only
    "onboarding.status": Rule(while_paused=True, this_pc_only=True),  # reading it: this PC only (progress and paired-device count)
    "help.diagnostics": Rule(confirm=True, this_pc_only=True, while_paused=True),
    "help.support_report": Rule(confirm=True, this_pc_only=True, while_paused=True),  # preview or save a local file; never sent
    "models.deep": Rule(this_pc_only=True, confirm=lambda data: data.get("action") == "start",
                        while_paused=lambda data: data.get("action") == "stop"),
    "voice.enroll": Rule(capability="assistant"),
    "voice.lock": Rule(while_paused=lambda data: data.get("action") == "on", capability="assistant"),
    # The owner's settings for a paired device (Iris Connect C1): only from this PC; while paused, grants can only
    # be taken away.
    "connect.device": Rule(this_pc_only=True, while_paused=lambda data: data.get("adds") is False),
    # Memory, preferences, reminders
    "memory.forget": Rule(confirm=True, while_paused=True),
    # Scoped memory v2 (jarvis_server/memory_v2.py): adding or editing needs the assistant grant; deleting is confirmed and
    # works while paused, like memory.forget.
    "memory.v2.write": Rule(capability="assistant"),
    "memory.v2.delete": Rule(confirm=True, while_paused=True),
    # Chat history (jarvis_core/chat_sessions.py): carrying on an old chat needs the assistant grant; deleting is this PC only
    # (deleting everything also confirmed), also while paused.
    "chat.resume": Rule(capability="assistant"),
    "chat.delete": Rule(this_pc_only=True, confirm=lambda data: data.get("all") is True, while_paused=True),
    # Iris Companion personalization (jarvis_server/companion_personal.py, docs/companion/PERSONALIZATION.md). A phone acts only on
    # its OWN data (the route enforces whose it is); this PC may manage any device. The on/off switch is this PC only; turning it
    # off is also allowed during an emergency stop. Deleting memory works while paused; the delete of everything is confirmed.
    "companion.feature": Rule(this_pc_only=True, while_paused=lambda data: data.get("on") is False),
    "companion.prefs": Rule(capability="assistant"),
    "companion.memory": Rule(capability="assistant"),
    "companion.memory.delete": Rule(capability="assistant", while_paused=True,
                                    confirm=lambda data: data.get("all") is True or data.get("everything") is True),
    "companion.rules": Rule(capability="assistant", while_paused=lambda data: data.get("action") == "remove"),
    "companion.briefing": Rule(capability="assistant"),
    "companion.history.clear": Rule(this_pc_only=True, while_paused=True),
    "memory.folders": Rule(this_pc_only=True, while_paused=lambda data: data.get("action") == "remove"),
    "preferences.set": Rule(),
    "preferences.forget": Rule(while_paused=True),
    "preferences.enabled": Rule(while_paused=lambda data: data.get("on") is False),
    "reminders.add": Rule(),
    "companion.clear": Rule(this_pc_only=True, while_paused=True),  # the Windows dashboard empties the Companion feed
    "guide.read": Rule(this_pc_only=True, while_paused=True),  # the desktop overlay's feed of guide drawings
    "guide.state": Rule(this_pc_only=True, while_paused=True),
    "guide.pill": Rule(this_pc_only=True, while_paused=True),  # Cancel / Now on the confirmation pill (jarvis_core/pill.py)
    "guide.clear": Rule(this_pc_only=True, while_paused=True),
    "reminders.change": Rule(while_paused=lambda data: data.get("action") in ("delete", "pause")),
    "watches.delete": Rule(while_paused=True),
    "phone.wake_samples": Rule(capability="assistant"),
    "phone.google_key": Rule(capability="assistant"),
    "device.status": Rule(while_paused=True),  # a paired device reporting its battery / OS / model
    # Iris Connect C2: pairing new devices (only at the PC, never while paused); a device offering its key
    "connect.pair": Rule(this_pc_only=True),
    # Install Tailscale and publish Iris to the owner's own tailnet: this PC only, confirmed. Stopping it always works.
    "connect.remote.setup": Rule(this_pc_only=True, confirm=lambda data: data.get("stop") is not True,
                                 while_paused=lambda data: data.get("stop") is True),
    "connect.pin": Rule(this_pc_only=True, while_paused=lambda data: data.get("adds") is False),  # PIN sign-in from other devices
    "connect.pair.cancel": Rule(this_pc_only=True, while_paused=True),
    "device.identity": Rule(while_paused=True),  # only an offer: the owner accepts it at the PC
    # The local-network listener: only at the PC; while paused it can only be turned off
    "connect.lan": Rule(this_pc_only=True, while_paused=lambda data: data.get("enabled") is False),
    # Other ways to connect (guided WireGuard + DuckDNS): only at the PC. New keys are confirmed (the old phone config stops
    # working) and refused in safe mode; removing the token and checking work while paused (they only reduce or read).
    "connect.alt.duckdns": Rule(this_pc_only=True),
    "connect.alt.forget": Rule(this_pc_only=True, confirm=True, while_paused=True),
    "connect.alt.wireguard": Rule(this_pc_only=True, confirm=True, in_safe_mode=False),
    "connect.alt.check": Rule(this_pc_only=True, while_paused=True),
    # The "Phone addresses" list: only at the PC; checking only reads; while paused the owner's list can only shrink
    "connect.addresses.check": Rule(this_pc_only=True, while_paused=True),
    "connect.addresses.custom": Rule(this_pc_only=True, while_paused=lambda data: data.get("action") == "remove"),
    # Other PCs (pc_link): this PC as a device of another one. Only at the PC, never for a phone. While paused only removing one
    # goes ahead; controlling the other PC's screen counts as driving a PC, so not in safe mode. The other PC checks its own grants.
    "connect.pcs": Rule(this_pc_only=True, while_paused=lambda data: data.get("action") == "remove"),
    "connect.pcs.use": Rule(this_pc_only=True),
    "connect.pcs.input": Rule(this_pc_only=True, in_safe_mode=False),
    # Privacy Mode (C4): the device's "privacy" grant; turning it on is confirmed on the screen; while paused only off
    "privacy.set": Rule(confirm=lambda data: data.get("on") is True, capability="privacy",
                        while_paused=lambda data: data.get("on") is False),
    # Shared folders (C5): only the owner at the PC shares; a device writes with its files.write grant; deleting and
    # replacing are confirmed; while paused nothing is written and folders can only be unshared
    "files.share": Rule(this_pc_only=True, while_paused=lambda data: data.get("op") == "remove"),
    # Notifications (C6): a phone posts with its "notifications" grant (dropped while paused); the PC manages them
    "device.notifications": Rule(capability="notifications", while_paused=True),
    "connect.notifications": Rule(this_pc_only=True, while_paused=True),
    # Clipboard (C7): a device sets the PC's clipboard with its "clipboard" grant (never while paused); the PC
    # decides which devices get its copies by themselves
    "clipboard.write": Rule(capability="clipboard"),
    # Continuity (C9): the PC sends to a phone (only at the PC; while paused only "stop ringing"); a phone opens a
    # link or presses media keys on the PC (its "continuity" grant; drives the PC, so not in safe mode)
    "connect.continuity": Rule(this_pc_only=True, while_paused=lambda data: data.get("kind") == "ring_stop"),
    "continuity.pc": Rule(capability="continuity", in_safe_mode=False),
    # Calls and replies (C10): only from Iris Desktop; dialling is confirmed; while paused only decline / hang up
    "connect.calls": Rule(this_pc_only=True, confirm=lambda data: data.get("kind") == "dial",
                          while_paused=lambda data: data.get("kind") in ("decline", "hangup")),
    "device.calls": Rule(capability="calls", while_paused=True),  # the phone reporting its call state
    "connect.clipboard": Rule(this_pc_only=True, while_paused=lambda data: data.get("on") is False),
    "files.write": Rule(capability="files.write",
                        confirm=lambda data: data.get("op") == "delete" or data.get("conflict") == "replace"),
}

# Every POST route of the server and what guards it: an ACTIONS name (the route calls `authorize`), "assistant"
# (a request to the assistant: the broker checks each tool call), "sign-in" (it is the sign-in or the helper's own
# signed channel) or "read" (looks something up, changes nothing).
ROUTES = {
    "/api/v1/session": "sign-in", "/local-login": "sign-in", "/login": "sign-in", "/app/register": "sign-in",
    "/helper/poll": "sign-in", "/helper/result": "sign-in",
    "/push/subscribe": "sign-in", "/push/unsubscribe": "sign-in", "/push/settings": "sign-in", "/push/test": "sign-in",
    "/api/v1/chat": "assistant", "/api/v1/voice": "assistant", "/text": "assistant", "/turn": "assistant",
    "/brain/v1/messages": "assistant",
    "/turn/preview": "read", "/api/v1/memory/search": "read",
    "/api/v1/approve": "approval.answer", "/approve": "approval.answer", "/api/v1/approve/voice": "approval.answer",
    "/api/v1/stop": "request.stop", "/stop": "request.stop", "/api/v1/chat/stop": "request.stop",
    "/api/v1/chat/stream": "assistant",
    "/api/v1/chat/pictures": "assistant",
    "/api/v1/chat/sessions/{session_id}/resume": "chat.resume", "/api/v1/chat/sessions/{session_id}/delete": "chat.delete",
    "/api/v1/chat/sessions/delete-all": "chat.delete",
    "/api/v1/memory/v2/add": "memory.v2.write", "/api/v1/memory/v2/update": "memory.v2.write",
    "/api/v1/memory/v2/delete": "memory.v2.delete",
    "/api/v1/companion/personal/feature": "companion.feature", "/api/v1/companion/prefs": "companion.prefs",
    "/api/v1/companion/memory/edit": "companion.memory", "/api/v1/companion/memory/delete": "companion.memory.delete",
    "/api/v1/companion/rules": "companion.rules", "/api/v1/companion/briefing/preview": "companion.briefing",
    "/api/v1/companion/personal/history/clear": "companion.history.clear",
    "/hangup": "read",  # ends the phone audio only; changes nothing on the server
    "/api/v1/control": "control", "/control": "control",
    "/api/v1/agents/answer": "agent.answer", "/claude/approve": "agent.answer",
    "/api/v1/claude/send": "claude.send", "/claude/send": "claude.send",
    "/api/v1/claude/start": "claude.start", "/claude/start": "claude.start",
    "/api/v1/codex/send": "codex.send", "/codex/send": "codex.send",
    "/screen/input": "screen.input",
    "/api/v1/dev/processes/{name}/stop": "dev.stop",
    "/api/v1/tasks/{task_id}/cancel": "task.cancel", "/api/v1/tasks/{task_id}/answer": "task.answer",
    "/api/v1/agent/tasks/{task_id}/pause": "agent.pause", "/api/v1/agent/tasks/{task_id}/resume": "agent.resume",
    "/api/v1/agent/tasks/{task_id}/stop": "task.cancel", "/api/v1/agent/tasks/{task_id}/retry": "agent.retry",
    "/api/v1/agent/tasks/{task_id}/answer": "task.answer", "/api/v1/agent/brain": "models.brains",
    "/api/v1/agent/enabled": "settings.agent_loop",
    "/api/v1/settings/mode": "settings.mode", "/api/v1/settings/grants": "settings.grants",
    "/api/v1/settings/roots": "settings.roots",
    "/api/v1/settings/local-only": "settings.local_only", "/api/v1/settings/video-engine": "settings.video_engine",
    "/api/v1/settings/act-mode": "settings.act_mode", "/api/v1/guide/pill/result": "guide.pill",
    "/api/v1/settings/audio-engine": "settings.audio_engine",
    "/api/v1/settings/secure-screen": "settings.secure_screen", "/api/v1/settings/unlock-setup": "settings.unlock_setup",
    "/api/v1/settings/unlock-enrol": "settings.unlock_enrol",
    "/api/v1/settings/secure-screen-control": "settings.secure_screen_control", "/api/v1/screen/secure/input": "screen.secure.input", "/api/v1/settings/keys": "settings.keys",
    "/api/v1/devices/revoke": "devices.revoke", "/app/devices/revoke": "devices.revoke",
    "/api/v1/models/unload": "models.unload", "/api/v1/models/deep": "models.deep",
    "/api/v1/models/install": "models.install", "/api/v1/models/choice": "models.select",
    "/api/v1/ai-hub/downloads": "models.download", "/api/v1/ai-hub/models/delete": "models.delete",
    "/api/v1/ai-hub/benchmark": "models.benchmark",
    "/api/v1/ai-hub/community/select": "models.select", "/api/v1/ai-hub/community/trust": "models.trust",
    "/api/v1/ai-hub/import": "models.import", "/api/v1/ai-hub/lab": "models.lab",
    "/api/v1/ai-hub/brains": "models.brains",
    "/api/v1/help/feedback": "help.feedback", "/api/v1/help/diagnostics/preview": "help.diagnostics",
    "/api/v1/help/support-report": "help.support_report", "/api/v1/help/troubleshoot/quick": "read",
    "/api/v1/help/troubleshoot/run": "read", "/api/v1/help/ask": "read",  # read the knowledge base; change nothing
    "/api/v1/setup/update": "onboarding.update",
    "/api/v1/connect/input/start": "connect.input.start", "/api/v1/connect/input/stop": "connect.input.stop",
    "/api/v1/connect/input/ready": "connect.input.ready",
    "/api/v1/connect/extended-display/start": "connect.extended_display.start",
    "/api/v1/connect/extended-display/stop": "connect.extended_display.stop",
    "/api/v1/connect/audio/settings": "connect.audio.settings",
    "/api/v1/connect/mic/settings": "connect.mic.settings",
    "/api/v1/connect/camera/settings": "connect.cam.settings",
    "/api/v1/live/setup": "live.setup",
    "/api/v1/live/session": "live.session", "/api/v1/live/tts/cancel": "request.stop",
    "/api/v1/live/chat": "assistant", "/api/v1/live/chat/stop": "request.stop",
    # Speech for the Live agent: their own owner check (this PC's desktop session or the agent's local token).
    "/api/v1/live/stt": "read", "/api/v1/live/tts": "read",
    "/voice/enroll": "voice.enroll", "/voice/save": "voice.enroll", "/voice/lock": "voice.lock",
    "/api/v1/voice/enroll": "voice.enroll", "/api/v1/voice/save": "voice.enroll", "/api/v1/voice/lock": "voice.lock",
    "/api/v1/memory/forget": "memory.forget", "/api/v1/memory/folders": "memory.folders",
    "/api/v1/preferences/set": "preferences.set", "/api/v1/preferences/forget": "preferences.forget",
    "/api/v1/preferences/enabled": "preferences.enabled",
    "/api/v1/reminders/add": "reminders.add", "/api/v1/reminders/{entry_id}/action": "reminders.change",
    "/api/v1/watches/{watch_id}/delete": "watches.delete",
    "/wake/samples": "phone.wake_samples", "/app/google-key": "phone.google_key",
    "/app/status": "device.status", "/api/v1/connect/devices/{device_id}": "connect.device",
    "/api/v1/connect/pin": "connect.pin",
    "/api/v1/connect/remote/setup": "connect.remote.setup",
    "/api/v1/connect/pair/start": "connect.pair", "/api/v1/connect/pair/cancel": "connect.pair.cancel",
    "/connect/pair": "sign-in",  # redeeming a pairing code: single use, attempt-capped, rate-limited
    "/connect/pair/begin": "sign-in",  # a one-time nonce for the proof; only while a pairing is open, capped, LAN listener only
    "/app/identity": "device.identity", "/api/v1/connect/lan": "connect.lan",
    "/api/v1/connect/alt/duckdns": "connect.alt.duckdns", "/api/v1/connect/alt/forget": "connect.alt.forget",
    "/api/v1/connect/alt/wireguard": "connect.alt.wireguard", "/api/v1/connect/alt/check": "connect.alt.check",
    "/api/v1/connect/addresses/check": "connect.addresses.check", "/api/v1/connect/addresses/custom": "connect.addresses.custom",
    "/api/v1/connect/pcs/look": "connect.pcs", "/api/v1/connect/pcs/pair": "connect.pcs",
    "/api/v1/connect/pcs/{pc_id}/change": "connect.pcs", "/api/v1/connect/pcs/{pc_id}/download": "connect.pcs.use",
    "/api/v1/connect/pcs/{pc_id}/upload": "connect.pcs.use", "/api/v1/connect/pcs/{pc_id}/clipboard": "connect.pcs.use",
    "/api/v1/connect/privacy": "privacy.set",
    "/api/v1/connect/files/shares": "files.share", "/api/v1/connect/files/upload": "files.write",
    "/api/v1/connect/files/upload/{upload_id}/chunk": "files.write",
    "/api/v1/connect/files/upload/{upload_id}/finish": "files.write",
    "/api/v1/connect/files/upload/{upload_id}/cancel": "files.write", "/api/v1/connect/files/change": "files.write",
    "/app/notifications": "device.notifications", "/api/v1/connect/notifications": "connect.notifications",
    "/api/v1/connect/clipboard/pc": "clipboard.write", "/api/v1/connect/clipboard": "connect.clipboard",
    "/api/v1/connect/continuity/send": "connect.continuity", "/api/v1/connect/continuity/pc": "continuity.pc",
    "/api/v1/connect/calls": "connect.calls", "/app/calls": "device.calls",
    "/api/v1/companion/events/read": "assistant", "/api/v1/companion/events/snooze": "assistant",
    "/api/v1/companion/events/dismiss": "assistant", "/api/v1/companion/events/clear": "companion.clear",
    "/api/v1/guide/state": "guide.state", "/api/v1/guide/clear": "guide.clear",
}

# What the owner may let a remote PIN session do: the things the call page has screens for. Everything else (files, clipboard,
# microphone, lock screen...) needs a paired device and is never given to a browser.
REMOTE_WEB_CHOICES = ("assistant", "screen.view", "screen.input", "agents", "pc.power")
# Actions without a capability of their own. A remote PIN session needs "assistant" for them ("agents" to stop a process),
# except the ones that only stop Iris or take access away.
_REMOTE_WEB_FREE = ("request.stop", "task.cancel", "devices.revoke", "connect.input.stop", "control")
_REMOTE_WEB_NEEDS = {"dev.stop": "agents"}


def remote_web(caller):
    """A browser signed in with the PIN from another device: not this PC, and no paired device behind it."""
    return not caller.this_pc and not caller.device


PIN_CANT_APPROVE = ("Signed in with only the PIN, you can say no but not yes. Approve it on the PC or on a paired phone. "
                    f"If this is your phone, turn on Trusted for it in {ASSISTANT_NAME} Desktop > My devices.")


def only_pin(caller):
    """Nothing but the PIN stands behind this caller: a browser signed in with it from another device, or a phone that got its
    key that way and that the owner has not marked Trusted at the PC. (Otherwise the browser would register as a phone first.)"""
    from . import app_devices

    return remote_web(caller) or bool(caller.device and app_devices.by_pin(caller.device))


def remote_web_grants():
    """What a remote PIN session may do right now. Anything unexpected in the setting gives nothing."""
    settings = state.load_settings()
    stored = settings.get("remote_web_grants")
    if settings.get("remote_pin_sign_in") is not True or not isinstance(stored, (list, tuple)):
        return ()
    return tuple(name for name in REMOTE_WEB_CHOICES if name in stored)


def granted(caller, capability):
    """Whether this caller has this capability: the one answer for actions, read routes and running streams."""
    if caller.unpaired:
        return False
    if caller.device:
        return _granted(caller.device, capability)
    return caller.this_pc or capability in remote_web_grants()


def not_granted(caller, capability):
    """The sentence for a refusal: whose permission is missing and where the owner changes it."""
    if remote_web(caller):
        return (f"A browser signed in with the PIN isn't allowed to: {_label(capability)}. Change it on the PC in "
                f"{ASSISTANT_NAME} Desktop > My devices > Pair, or pair this device.")
    return f"This device isn't allowed to: {_label(capability)}. Change it in {ASSISTANT_NAME} Desktop > Devices."


CODE_ACTIONS_LABEL = f"Safe mode is on: {ASSISTANT_NAME} doesn't control the PC or message coding agents. Change the mode at the PC."


def authorize(action, data=None, caller=None, *, quiet=False):
    """None when this direct action may go ahead; otherwise (message, http status) to refuse it. Audited either way,
    except quiet=True for re-checks that repeat every second or sentence during a call (a refusal is always audited:
    one Iris Live call wrote an "allowed" entry every second, 2026-12-01)."""
    rule = ACTIONS[action]
    data = data or {}
    caller = caller or Caller()
    reason = None
    capability = rule.needs_capability(data)
    if not capability and remote_web(caller) and action not in _REMOTE_WEB_FREE:
        capability = _REMOTE_WEB_NEEDS.get(action, "assistant")
    if caller.unpaired:  # a device key that resolves to no paired device (removed, never paired): never an empty device id
        reason = (f"This device isn't paired with {ASSISTANT_NAME} any more.", 403)
    elif rule.needs_this_pc(data) and not caller.this_pc:
        reason = (f"This setting can only be changed on the PC itself ({ASSISTANT_NAME} Desktop or the HUD there).", 403)
    elif capability and not granted(caller, capability):
        reason = (not_granted(caller, capability), 403)
    elif rule.not_by_pin and only_pin(caller) and rule.not_by_pin(data):
        reason = (PIN_CANT_APPROVE, 403)
    elif action in strict_local.EXTERNAL_AI_ACTIONS and strict_local.enabled():
        reason = (strict_local.SENTENCE + " Sending to Claude Code or Codex would leave this PC.", 403)
        strict_local.audit_block("external_ai_action", action)
    elif state.paused() and not rule.allowed_paused(data):
        reason = (f"{ASSISTANT_NAME} is paused. Tap Resume first.", 409)
    elif not rule.in_safe_mode and state.load_settings().get("mode") == "safe":
        reason = (CODE_ACTIONS_LABEL, 403)
    elif rule.needs_confirm(data) and data.get("confirmed") is not True:
        reason = ("Confirm first.", 400)
    detail = {"action": action, "channel": caller.channel, "device": caller.device}
    if action == "control":
        detail["control"] = str(data.get("action", ""))[:40]
    if reason:
        detail["why"] = reason[0][:80]
    if reason or not quiet:
        state.audit("direct_action", "refused" if reason else "allowed", detail)
    return reason


def _granted(device_id, capability):
    from . import app_devices

    return app_devices.allowed(device_id, capability)


def _label(capability):
    from . import app_devices

    return app_devices.CAPABILITIES.get(capability, capability).lower()


# ---------- tool calls (the broker's rules, kept here so both kinds of request share one place) ----------

def tool_decision(risk, *, channel, mode, grant=None, grants=(), can_confirm=False):
    """What the broker does with a tool call of this risk: ("allow", why), ("deny", why) or ("confirm", "").
    Emergency stop and a stopped request are checked by the broker before (they apply to every risk)."""
    if channel == "unattended" and risk != "read":
        return "deny", "background jobs may only use read-only tools"
    if mode == "safe" and risk != "read":
        return "deny", "safe mode allows read-only tools only"
    if channel == "mcp" and risk not in ("read", "routine"):  # an MCP client can never approve anything
        return "deny", "needs approval on the PC: an MCP client cannot approve this action"
    if risk == "advanced" and mode != "advanced":
        return "deny", "this action needs advanced mode, which only you can enable in the dashboard"
    if risk in ("read", "routine"):
        return "allow", "allowed by mode"
    if risk == "consequential" and grant and grant in set(grants):
        return "allow", f"pre-approved grant {grant}"
    if channel == "voice":
        return "deny", "voice commands cannot approve consequential actions; type the request instead"
    if not can_confirm:
        return "deny", "this action needs confirmation from the dashboard or an interactive terminal"
    return "confirm", ""
