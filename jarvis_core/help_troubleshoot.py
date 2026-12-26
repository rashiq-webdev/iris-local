"""Deterministic troubleshooting flows of the Help Center: data plus code, no model, no network, no I/O.

A flow is an ordered list of checks. Each check reads a READ-ONLY diagnostic snapshot (a plain dict built by
jarvis_core.help_diagnostics, or by the phone app) and answers ok / problem / unknown / expected, with a plain-language
explanation and safe next actions. A next action is either a registered navigation entry (help_registry) or a short
instruction; never a command, a URL or a file path.

    run_flow("engine_unavailable", snapshot) -> {flow_id, outcome, primary, steps, next_actions, article_id, notes}

outcome: "problem_found" (primary names the first failing check), "expected_behavior" (the situation is by design),
"all_checks_passed" or "inconclusive" (nothing failed but some checks could not be answered). The snapshot is never
modified and never read from disk here: missing fields are simply "unknown". Thresholds are never invented: storage and
memory checks compare what is needed with what is free, both taken from the snapshot.
"""
from dataclasses import dataclass
import math

from . import help_brand, help_errors, help_registry

SNAPSHOT_VERSION = 1


def nav(action, **params):
    return {"type": "navigate", "action": action, "params": dict(params)}


def say(text):
    return {"type": "instruction", "text": text}


class _View:
    """Typed, tolerant access to a snapshot dict (a wrong type is treated as missing)."""

    def __init__(self, snapshot):
        self.s = snapshot if isinstance(snapshot, dict) else {}

    def _group(self, name):
        value = self.s.get(name)
        return value if isinstance(value, dict) else {}

    def flag(self, key):
        value = self.s.get(key)
        return value if isinstance(value, bool) else None

    def num(self, key):
        value = self.s.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        return float(value)

    def text(self, key):
        value = self.s.get(key)
        return value if isinstance(value, str) else None

    def perm(self, name):
        return self._group("permissions").get(name)

    def service(self, name):
        return self._group("services").get(name)

    def feature(self, name):
        return self._group("features").get(name)

    def error_category(self):
        if "last_error" not in self.s:
            return None  # not reported: unknown
        error = self.text("last_error")
        return help_errors.explain_error(error)["category"] if error else "none"


OK, PROBLEM, UNKNOWN, EXPECTED = "ok", "problem", "unknown", "expected"


def _is(value, bad, good=None):
    """problem when value in bad; ok when value in good (or any other known value when good is None); else unknown."""
    if value is None or value == "unknown":
        return UNKNOWN
    if value in bad:
        return PROBLEM
    return OK if (good is None or value in good) else UNKNOWN


def _less(have, need):
    if have is None or need is None:
        return UNKNOWN
    return PROBLEM if have < need else OK


@dataclass(frozen=True)
class Check:
    id: str
    question: str
    ok: str
    problem: str
    evaluate: object  # callable(_View) -> ok | problem | unknown | expected
    actions: tuple = ()
    unknown: str = "Help could not tell: this was not part of the information available."
    expected: str = ""


@dataclass(frozen=True)
class Flow:
    id: str
    title: str
    article_id: str
    checks: tuple
    notes: tuple = ()


def _flow(flow_id, title, article_id, *checks, notes=()):
    return Flow(flow_id, title, article_id, tuple(checks), tuple(notes))


AI_HUB = nav("desktop.open_ai_hub", tab="explore")
AI_HUB_DOWNLOADS = nav("desktop.open_ai_hub", tab="downloads")
AI_HUB_INSTALLED = nav("desktop.open_ai_hub", tab="installed")
OVERVIEW = nav("desktop.open_ai_hub", tab="overview")
SETTINGS_GENERAL = nav("desktop.open_settings", tab="general")
MY_DEVICES = nav("desktop.open_section", section="devices")
PAIR = nav("desktop.open_devices", tab="pair")
ANDROID_DEVICES = nav("android.open_tab", tab="devices")
ANDROID_PHONE = nav("android.open_screen", screen="this_phone")

_ENGINE = Check("engine_running", "Is the local AI engine running?", "The AI engine answered.",
                "The AI engine is not answering. The program that runs the AI on this PC is stopped or still starting.",
                lambda v: _is(v.text("engine_health"), ("down", "starting"), ("ok",)),
                (say("If the PC just started, wait about a minute."), OVERVIEW, say("If it stays down, restart the PC, then use Repair in Settings, About.")))
_SETUP = Check("setup_complete", "Was setup finished on this PC?", "Setup is complete.",
               "Setup is not finished, so some parts are missing.",
               lambda v: _is({True: "yes", False: "no", None: None}[v.flag("setup_ready")], ("no",), ("yes",)),
               (say("Finish setup if the app offers it, then try again."),))
_ONLINE = Check("device_online", "Is this device online?", "This device is online.",
                "This device has no internet or network connection.",
                lambda v: _is(v.text("connectivity"), ("offline",), None),
                (say("Connect to Wi-Fi or mobile data, then try again."),))
_PAIRED = Check("paired", "Is this device paired with the PC?", "The device is paired.",
                "The device is not paired, or its pairing is no longer valid.",
                lambda v: _is(v.text("pairing"), ("unpaired", "failed", "expired"), ("paired",)),
                (PAIR, say("Pair again with a new code.")))
_SIGNIN = Check("signin_accepted", "Did the PC accept this device's sign-in?", "No sign-in problem was reported.",
                "The PC refused this device's sign-in. This is a permission problem, not a network problem.",
                lambda v: UNKNOWN if v.error_category() is None else (PROBLEM if v.error_category() in ("auth", "permission") else OK),
                (MY_DEVICES, say("Check My devices, then pair again if the device is missing.")))
_REACH = Check("pc_reachable", "Can the PC be reached?", "The PC answered.",
               "The PC cannot be reached: it may be asleep or off, {product} may be closed, or the private network is down.",
               lambda v: _is(v.text("connectivity"), ("pc_unreachable", "timeout"), ("online", "pc_reachable")),
               (say("Check that the PC is on, awake and that {product} is running."), say("Check Tailscale on both devices if you use it."),
                ANDROID_DEVICES))


def _mem_check():
    return Check("enough_memory", "Is there enough free memory for this model?", "There is enough free memory.",
                 "There is less free memory than the model needs.",
                 lambda v: _less(v.num("free_memory_gb"), v.num("needed_memory_gb")),
                 (say("Close other big programs and try again."), AI_HUB, say("Choose a smaller model.")))


def _storage_check():
    return Check("enough_storage", "Is there enough free storage for the download?", "There is enough free storage.",
                 "There is less free storage than the download needs.",
                 lambda v: _less(v.num("free_storage_gb"), v.num("needed_storage_gb")),
                 (AI_HUB_INSTALLED, say("Delete models you do not use, or free space on the drive, then start the download again.")))


def _perm_check(check_id, name, question, ok, problem, actions, bad=("denied",), good=("granted",)):
    return Check(check_id, question, ok, problem, lambda v: _is(v.perm(name), bad, good), actions)


FLOWS = {flow.id: flow for flow in (
    _flow("engine_unavailable", "AI engine unavailable", "ai.engine-unavailable", _SETUP, _ENGINE),
    _flow("no_model_installed", "No model installed", "ai.no-model-installed", _ENGINE,
          Check("model_present", "Is at least one model installed?", "A model is installed.", "No model is installed yet.",
                lambda v: UNKNOWN if v.num("installed_model_count") is None else (PROBLEM if v.num("installed_model_count") < 1 else OK),
                (AI_HUB, say("Choose a model that fits this PC and confirm the download.")))),
    _flow("no_compatible_model", "No compatible model", "ai.no-compatible-model",
          Check("model_fits", "Does the selected model fit this PC?", "The selected model fits.",
                "The selected model does not fit this PC.",
                lambda v: UNKNOWN if v.flag("model_fits") is None else (OK if v.flag("model_fits") else PROBLEM),
                (AI_HUB, say("Pick a smaller model from the recommended list."))),
          _mem_check(), _storage_check()),
    _flow("download_interrupted", "Download interrupted", "ai.download-interrupted",
          Check("download_state", "Did the download stop before it finished?", "No interrupted download was reported.",
                "The download stopped before it finished. A restart usually resumes it.",
                lambda v: _is(v.text("model_status"), ("download_interrupted", "failed"), None),
                (AI_HUB_DOWNLOADS, say("Choose Retry: the download continues where it stopped."))),
          _ONLINE, _storage_check()),
    _flow("insufficient_storage", "Not enough storage", "ai.insufficient-storage", _storage_check()),
    _flow("insufficient_memory", "Not enough memory", "ai.no-compatible-model", _mem_check()),
    _flow("pc_disconnected", "PC disconnected", "con.phone-cannot-connect", _ONLINE, _PAIRED, _REACH, _SIGNIN),
    _flow("pairing_failed", "Pairing failed", "con.pairing-failed", _ONLINE,
          Check("pairing_state", "Is there a valid pairing?", "The pairing is valid.",
                "The pairing did not complete or has expired. A code works once and lasts 5 minutes.",
                lambda v: _is(v.text("pairing"), ("unpaired", "failed", "expired"), ("paired",)),
                (PAIR, say("Start a new pairing on the PC and enter the new code at once."))), _SIGNIN),
    _flow("network_timeout", "Network timeout", "con.network-timeout", _ONLINE,
          Check("answers_in_time", "Does the other side answer in time?", "Answers arrived in time.",
                "The other side is too slow to answer or does not answer.",
                lambda v: _is(v.text("connectivity"), ("timeout", "pc_unreachable"), ("online", "pc_reachable")),
                (say("Check that both devices are online and the PC is awake."), say("Try again in a moment.")))),
    _flow("mic_permission_denied", "Microphone permission denied", "voice.cannot-hear-me",
          _perm_check("mic_allowed", "microphone", "Is the microphone allowed for the app?", "The microphone is allowed.",
                      "The microphone is blocked for the app, so it cannot hear you.",
                      (ANDROID_PHONE, say("Allow the microphone for the app in the device settings.")))),
    _flow("voice_recognition_failure", "Voice recognition failure", "voice.recognition-failure",
          _perm_check("mic_allowed", "microphone", "Is the microphone allowed?", "The microphone is allowed.",
                      "The microphone is blocked.", (say("Allow the microphone in the device settings."),)),
          Check("hears_sound", "Is the microphone picking up sound?", "Sound is coming in.", "The microphone is silent.",
                lambda v: _is(v.service("audio_input"), ("silent",), ("ok",)),
                (say("Check that the right microphone is selected and not muted."),)),
          Check("speech_engine", "Is speech recognition working?", "Speech recognition is working.",
                "Speech recognition failed. Tamil needs its own speech model and can be slow while the graphics card is busy.",
                lambda v: _is(v.service("speech"), ("failed",), ("ok",)),
                (nav("desktop.open_settings", tab="voice"), say("Try a short, clear sentence in a quiet place."))), _ENGINE),
    _flow("bluetooth_audio", "Bluetooth audio", "voice.bluetooth",
          Check("bt_connected", "Is the Bluetooth device connected?", "The Bluetooth device is connected.",
                "The Bluetooth device is not connected.",
                lambda v: _is(v.service("bluetooth_audio"), ("disconnected",), ("connected",)),
                (say("Reconnect the headset in the device's Bluetooth settings."),)),
          Check("bt_hears", "Is sound coming through?", "Sound is coming through.", "No sound is coming through.",
                lambda v: _is(v.service("audio_input"), ("silent",), ("ok",)),
                (say("Switch back to the device's own microphone and speaker to compare."),)),
          notes=("Bluetooth headsets have not been tested with the product; these checks are general.",)),
    _flow("remote_lag", "Remote desktop lag", "rd.lag",
          _ONLINE,
          Check("link_speed", "Is the link between the devices slow?", "No slow link was reported.", "The link is slow or delayed.",
                lambda v: _is(v.service("remote_latency"), ("high",), ("good",)),
                (say("Move closer to the router or use the same Wi-Fi as the PC."),
                 say("Choose a lower quality in the remote desktop view."))),
          Check("pc_busy", "Is the PC busy with a big AI task?", "No conflict was reported.", "The PC is out of memory, which slows everything.",
                lambda v: UNKNOWN if v.num("free_memory_gb") is None or v.num("needed_memory_gb") is None else _less(v.num("free_memory_gb"), v.num("needed_memory_gb")),
                (say("Close big programs on the PC."),))),
    _flow("blank_remote_display", "Blank remote display", "rd.blank-display",
          Check("privacy_mode", "Is Privacy Mode on?", "Privacy Mode is off.",
                "Privacy Mode is on.", lambda v: EXPECTED if v.service("privacy_mode") == "on" else _is(v.service("privacy_mode"), (), ("off",)),
                (nav("desktop.open_devices", tab="privacy"),),
                expected="Privacy Mode is on. The PC's own screens are dark on purpose while you work remotely; the remote view should still show the PC."),
          Check("video_ok", "Is the video stream working?", "The video stream is working.", "The video stream failed.",
                lambda v: _is(v.service("video_stream"), ("failed", "fell_back"), ("ok",)),
                (nav("desktop.open_settings", tab="general"), say("Switch the screen video engine to Python and reconnect."))),
          Check("display_state", "Does the remote view show a blank picture?", "The picture is not blank.", "The remote picture is blank.",
                lambda v: _is(v.service("remote_display"), ("blank",), ("ok",)),
                (say("Reconnect to the PC."), say("If the PC is locked or asleep, wake it at the PC.")))),
    _flow("video_engine_failure", "Video engine failure", "rd.video-engine",
          Check("stream_state", "Did the screen video stream fail?", "The stream is fine.", "The stream failed or fell back to the standard engine.",
                lambda v: _is(v.service("video_stream"), ("failed", "fell_back"), ("ok",)),
                (nav("desktop.open_settings", tab="general"), say("Set the screen video engine to Python."))),
          Check("engine_choice", "Which video engine is selected?", "The standard (Python) engine is selected.",
                "The experimental native video engine is selected.",
                lambda v: _is(v.service("video_engine"), ("native",), ("python",)),
                (nav("desktop.open_settings", tab="general"),)),
          notes=("The native video engine is experimental and off by default; the Python engine is the fallback.",)),
    _flow("companion_missing", "Companion missing", "comp.missing",
          Check("companion_present", "Is the floating Companion installed and switched on?", "The Companion is present.",
                "The Companion is not installed or not switched on. It is off until you turn it on.",
                lambda v: _is(v.service("companion"), ("missing", "off"), ("installed", "on")),
                (nav("android.open_screen", screen="this_phone"), say("Turn the Companion on in the app."))),
          _perm_check("overlay_allowed", "overlay", "Is 'Display over other apps' allowed?", "The overlay permission is granted.",
                      "The overlay permission is denied.", (say("Allow 'Display over other apps' for the app in Android settings."),))),
    _flow("overlay_permission_denied", "Overlay permission denied", "comp.overlay-permission",
          _perm_check("overlay_allowed", "overlay", "Is 'Display over other apps' allowed?", "The overlay permission is granted.",
                      "The overlay permission is denied, so the floating button cannot appear.",
                      (nav("android.open_screen", screen="this_phone"),
                       say("Allow 'Display over other apps' for the app in Android settings.")))),
    _flow("background_service_stopped", "Background service stopped", "comp.battery-optimization",
          Check("service_running", "Is the app's background service running?", "The service is running.",
                "The background service has stopped.",
                lambda v: _is(v.service("background_service"), ("stopped",), ("running",)),
                (say("Open the app once to start it again."),)),
          _perm_check("battery_unrestricted", "battery_optimization", "Is the app exempt from battery optimisation?",
                      "The app is exempt from battery optimisation.", "Battery optimisation may stop the app in the background.",
                      (say("In Android settings, set the app's battery use to unrestricted."),),
                      bad=("optimized", "denied"), good=("exempt", "granted"))),
    _flow("battery_optimization", "Battery optimisation", "comp.battery-optimization",
          Check("battery_unrestricted", "Is the app exempt from battery optimisation?", "The app is exempt.",
                "Battery optimisation is on for the app and may stop it.",
                lambda v: _is(v.perm("battery_optimization"), ("optimized", "denied"), ("exempt", "granted")),
                (say("In Android settings, set the app's battery use to unrestricted."),
                 say("Some phone makers have extra background limits; check the maker's own battery page.")))),
    _flow("app_startup_failure", "App startup failure", "inst.app-wont-start",
          Check("started_ok", "Did the app report a failed start?", "No failed start was reported.", "The app failed to start.",
                lambda v: _is(v.service("startup"), ("failed",), ("ok",)),
                (say("Restart the PC and open the app again."),)), _SETUP, _ENGINE),
    _flow("update_failure", "Update failure", "inst.update-failure",
          Check("update_state", "Did the update check or download fail?", "No update failure was reported.", "The update failed.",
                lambda v: _is(v.service("updater"), ("failed",), ("ok",)),
                (nav("desktop.open_settings", tab="about"),)), _ONLINE,
          Check("update_not_security", "Was the file rejected by a security check?", "No security check failed.",
                "The file was rejected by a security check (checksum or signature). It must not be installed by hand.",
                lambda v: UNKNOWN if v.error_category() is None else (PROBLEM if v.error_category() == "security" else OK),
                (say("Delete the download and get it again from the official release page."),))),
)}
FLOW_IDS = tuple(FLOWS)
EXPECTED_FLOW_COUNT = 21


def _step(check, status):
    text = {OK: check.ok, PROBLEM: check.problem, EXPECTED: check.expected or check.problem}.get(status, check.unknown)
    actions = [dict(a, text=help_brand.fill(a["text"])) if a.get("type") == "instruction" else dict(a) for a in check.actions]
    return {"id": check.id, "question": help_brand.fill(check.question), "status": status, "explanation": help_brand.fill(text),
            "next_actions": actions if status in (PROBLEM, EXPECTED) else []}


def run_flow(flow_id, snapshot):
    """Run one flow against a snapshot. Pure and deterministic; an unknown flow id raises KeyError."""
    flow = FLOWS[flow_id]
    view = _View(snapshot)
    steps = []
    for check in flow.checks:
        try:
            status = check.evaluate(view)
        except Exception:  # noqa: BLE001 - a malformed snapshot must never break Help
            status = UNKNOWN
        steps.append(_step(check, status if status in (OK, PROBLEM, EXPECTED) else UNKNOWN))
    primary = next((s for s in steps if s["status"] == PROBLEM), None)
    expected = next((s for s in steps if s["status"] == EXPECTED), None)
    if primary and not expected:
        outcome = "problem_found"
    elif expected:
        outcome = "expected_behavior"
        primary = expected
    elif any(s["status"] == UNKNOWN for s in steps):
        outcome = "inconclusive"
    else:
        outcome = "all_checks_passed"
    return {"flow_id": flow.id, "title": flow.title, "outcome": outcome, "primary": primary["id"] if primary else None,
            "steps": steps, "next_actions": list(primary["next_actions"]) if primary else [], "article_id": flow.article_id,
            "notes": [help_brand.fill(n) for n in flow.notes]}


def validate_flows():
    """Problems in the flow data itself (used by tests): every next action must be valid in the registry."""
    problems = []
    for flow in FLOWS.values():
        if not flow.checks:
            problems.append(f"{flow.id}: no checks")
        for check in flow.checks:
            for action in check.actions:
                if action.get("type") == "navigate":
                    bad = help_registry.validate_action({"action": action["action"], "params": action["params"]})
                    if bad:
                        problems.append(f"{flow.id}/{check.id}: {bad}")
                elif action.get("type") != "instruction" or not action.get("text"):
                    problems.append(f"{flow.id}/{check.id}: bad action {action!r}")
    return problems
