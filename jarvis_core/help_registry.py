"""The navigation registry of the Help Center: the real screens and features a help article may point to.

Help articles never carry URLs, commands or free-form targets. A navigation action is only
    {"action": <registered id>, "params": {<name>: <one of a fixed set of strings>}}
and is checked here. The registry only DESCRIBES where to go (``resolve``); the app's own UI does the navigating.

Derived from the code (a drift test in tests/test_help_registry.py compares these tables with the sources):
  - desktop/src/nav.tsx            Section ids (the sidebar); AiHub.tsx, Settings.tsx and Devices.tsx tab ids
  - android .../companion/core/FeatureRegistry.kt   feature ids, stable flag, target kind and value
  - android .../companion/core/CompanionNotifier.kt FeatureIntents: the only tab/screen/classic names it opens
Android local actions (pause, emergency stop, mute, talk) and deep links are NOT navigation and are not registered:
help only explains them.
"""
from dataclasses import dataclass

# --- Windows (desktop/src/nav.tsx) ---------------------------------------------------------------------------------
DESKTOP_SECTIONS = (
    "overview", "chat", "jarvis-live", "ai-hub", "ai-workspace", "models", "memory", "devices", "files", "phone", "notifications",
    "companion", "tasks", "developer", "security", "settings", "help",
)
DESKTOP_SECTION_LABELS = {
    "overview": "Home", "chat": "Ask Iris", "jarvis-live": "Live voice call (preview)", "ai-hub": "AI Hub", "ai-workspace": "AI workspace (agent plans and progress)",
    "models": "Models (opens the AI Hub, Brains tab)", "memory": "Memory", "devices": "My devices", "files": "Files",
    "phone": "Phone screen", "notifications": "Notifications", "companion": "Companion", "tasks": "Tasks",
    "developer": "Developer", "security": "Security", "settings": "Settings", "help": "Help Center",
}
AI_HUB_TABS = ("overview", "explore", "installed", "downloads", "brains", "community")
SETTINGS_TABS = ("general", "brain", "voice", "startup", "about")
DEVICES_TABS = ("devices", "pair", "pcs", "privacy")
TABS_BY_SCREEN = {"ai-hub": AI_HUB_TABS, "settings": SETTINGS_TABS, "devices": DEVICES_TABS}

# Guided-tour anchors: the ONLY elements a tour may point at. Each is a `data-tour="<id>"` attribute on a real element of
# the desktop app; the value is the screen it lives on (None = visible on every screen, the sidebar). A drift test
# (tests/test_help_tours.py) checks this table against desktop/src/tourAnchors.ts and the data-tour attributes in the sources.
TOUR_ANCHORS = {
    "nav-overview": None, "nav-chat": None, "nav-devices": None, "nav-help": None,
    "overview-ask": "overview", "overview-quick": "overview", "overview-stop": "overview",
    "chat-input": "chat", "chat-mic": "chat", "chat-send": "chat",
    "devices-pair": "devices", "devices-privacy": "devices", "devices-privacy-toggle": "devices",
}

# --- Android ------------------------------------------------------------------------------------------------------
ANDROID_TABS = ("home", "ai", "devices", "activity", "settings")
ANDROID_SCREENS = ("ai_hub", "this_phone", "lock_control")
# Native overlays of the main app (FeatureIntents.APP_SCREENS in CompanionNotifier.kt): opened inside AppShellActivity.
ANDROID_APP_SCREENS = ("pc_live", "iris_live", "pc_tools", "pc_files", "pc_mic", "pc_sound", "pc_cam", "pc_talk", "pc_senses", "claude_codex")
ANDROID_CLASSIC = ("live", "screen", "pc", "home")

# id -> (stable, target kind, target value). Kind "local" is an in-app action and is never a navigation target.
ANDROID_FEATURES = {
    "ask_jarvis": (True, "tab", "ai"), "voice_assistant": (True, "local", "talk"),
    "jarvis_live": (True, "screen", "iris_live"), "chat_history": (True, "tab", "ai"),
    "ai_hub": (True, "screen", "ai_hub"), "model_selection": (True, "screen", "ai_hub"),
    "brain_profiles": (False, "screen", "ai_hub"), "ai_security_lab": (False, "screen", "ai_hub"),
    "remote_desktop": (True, "screen", "pc_live"), "privacy_mode": (True, "screen", "pc_live"),
    "pc_files": (True, "tab", "devices"), "pc_camera": (False, "screen", "pc_cam"),
    "pc_microphone": (False, "screen", "pc_mic"), "pc_system_sound": (False, "screen", "pc_sound"),
    "talk_through_pc": (False, "screen", "pc_talk"), "pc_keyboard_trackpad": (True, "screen", "pc_live"),
    "pc_status": (True, "tab", "devices"), "power_controls": (True, "screen", "lock_control"),
    "paired_devices": (True, "tab", "devices"), "phone_mirroring": (True, "tab", "devices"),
    "file_transfer": (True, "tab", "devices"), "clipboard_sharing": (True, "tab", "devices"),
    "keyboard_mouse_sharing": (True, "tab", "devices"), "notification_sync": (True, "screen", "this_phone"),
    "media_controls": (True, "tab", "devices"), "network_status": (True, "tab", "devices"),
    "claude_activity": (True, "screen", "claude_codex"), "codex_activity": (True, "screen", "claude_codex"),
    "developer_approvals": (True, "screen", "claude_codex"), "running_tasks": (True, "tab", "activity"),
    "scheduled_tasks": (False, "tab", "activity"), "reminders": (False, "tab", "activity"),
    "download_progress": (True, "screen", "ai_hub"), "personal_updates": (False, "tab", "activity"),
    "pause_jarvis": (True, "local", "pause_jarvis"), "emergency_stop": (True, "local", "emergency_stop"),
    "mute_assistant": (True, "local", "mute_assistant"), "stop_request": (True, "local", "stop_request"),
    "device_revocation": (False, "tab", "devices"), "privacy_settings": (True, "screen", "this_phone"),
}

# Cross-cutting product topics an article can be about (not a screen). id -> (platform, stable)
PRODUCT_FEATURES = {
    "setup": ("windows", True), "updates": ("both", True), "branding_migration": ("both", True),
    "wake_word": ("both", True), "cloud_brain": ("windows", True), "cloud_providers_extra": ("windows", False),
    "local_only": ("both", True), "remote_access": ("both", True), "native_engines": ("windows", False),
    "community_models": ("windows", False), "deep_brain": ("windows", False), "voice_lock": ("windows", True),
    "quick_ask": ("windows", True), "data_storage": ("both", True), "permission_modes": ("windows", True),
    "companion_orb": ("android", True), "help_center": ("both", True), "hey_iris": ("both", False),
    "bluetooth_audio": ("both", False), "tamil_voice": ("both", False), "troubleshooting": ("both", True),
}


@dataclass(frozen=True)
class Feature:
    id: str
    platform: str  # windows | android | both
    stable: bool
    title: str = ""


def _build_features():
    found = {}
    for section in DESKTOP_SECTIONS:
        # "jarvis-live" is labelled preview in the sidebar; "models" is the old name of the AI Hub's Brains tab.
        found[section] = Feature(section, "windows", section != "jarvis-live", DESKTOP_SECTION_LABELS[section])
    for feature_id, (stable, _kind, _value) in ANDROID_FEATURES.items():
        # the Android registry wins when an id is also a desktop section name (none today)
        found[feature_id] = Feature(feature_id, "android", stable, feature_id.replace("_", " "))
    for feature_id, (platform, stable) in PRODUCT_FEATURES.items():
        found[feature_id] = Feature(feature_id, platform, stable, feature_id.replace("_", " "))
    return found


FEATURES = _build_features()
PLATFORMS = ("windows", "android", "both")


def feature(feature_id):
    return FEATURES.get(feature_id)


def is_feature(feature_id):
    return isinstance(feature_id, str) and feature_id in FEATURES


# --- navigation actions ----------------------------------------------------------------------------------------------
NAVIGABLE_ANDROID = tuple(i for i, (_s, kind, _v) in ANDROID_FEATURES.items() if kind != "local")


@dataclass(frozen=True)
class ActionSpec:
    id: str
    platform: str
    label: str
    params: tuple  # ((name, allowed values, required), ...)


ACTIONS = {spec.id: spec for spec in (
    ActionSpec("desktop.open_section", "windows", "Open a screen of the Windows app",
               (("section", DESKTOP_SECTIONS, True),)),
    ActionSpec("desktop.open_ai_hub", "windows", "Open the AI Hub", (("tab", AI_HUB_TABS, False),)),
    ActionSpec("desktop.open_settings", "windows", "Open Settings", (("tab", SETTINGS_TABS, False),)),
    ActionSpec("desktop.open_devices", "windows", "Open My devices", (("tab", DEVICES_TABS, False),)),
    ActionSpec("android.open_tab", "android", "Open a tab of the Android app", (("tab", ANDROID_TABS, True),)),
    ActionSpec("android.open_screen", "android", "Open a screen of the Android app",
               (("screen", ANDROID_SCREENS + ANDROID_APP_SCREENS, True),)),
    ActionSpec("android.open_classic", "android", "Open a tab of the classic Android view",
               (("tab", ANDROID_CLASSIC, True),)),
    ActionSpec("android.open_feature", "android", "Open the screen of an Android feature",
               (("feature", NAVIGABLE_ANDROID, True),)),
)}

ENTRY_KEYS = {"action", "params", "label"}
MAX_LABEL = 80


class InvalidAction(ValueError):
    """A navigation entry that is not exactly a registered action with allowed parameters."""


def validate_action(entry):
    """Return None when `entry` is a valid navigation entry, else a short reason. Never raises."""
    if not isinstance(entry, dict):
        return "a navigation entry must be an object"
    extra = set(entry) - ENTRY_KEYS
    if extra:
        return f"unknown keys {sorted(extra)}"
    action = entry.get("action")
    if not isinstance(action, str):
        return "action must be a string"
    spec = ACTIONS.get(action)
    if spec is None:
        return f"unknown action {action!r}"
    params = entry.get("params", {})
    if not isinstance(params, dict):
        return "params must be an object"
    allowed = {name: (values, required) for name, values, required in spec.params}
    for name, value in params.items():
        if name not in allowed:
            return f"{action}: unknown parameter {name!r}"
        if not isinstance(value, str) or value not in allowed[name][0]:
            return f"{action}: parameter {name!r} must be one of the registered values"
    for name, (_values, required) in allowed.items():
        if required and name not in params:
            return f"{action}: missing parameter {name!r}"
    label = entry.get("label")
    if label is not None:
        texts = label.values() if isinstance(label, dict) else [label]
        for text in texts:
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_LABEL:
                return "label must be short plain text"
        if isinstance(label, dict) and set(label) - {"en", "ta"}:
            return "label languages must be en or ta"
    return None


def action_feature_platform(entry):
    return ACTIONS[entry["action"]].platform


def resolve(entry):
    """The fixed descriptor of a VALIDATED entry: where the app should navigate. Raises InvalidAction otherwise."""
    problem = validate_action(entry)
    if problem:
        raise InvalidAction(problem)
    action, params = entry["action"], entry.get("params", {})
    if action == "desktop.open_section":
        section = params["section"]
        target = {"screen": "ai-hub", "tab": "brains"} if section == "models" else {"screen": section}
    elif action == "desktop.open_ai_hub":
        target = {"screen": "ai-hub", "tab": params.get("tab", "overview")}
    elif action == "desktop.open_settings":
        target = {"screen": "settings", "tab": params.get("tab", "general")}
    elif action == "desktop.open_devices":
        target = {"screen": "devices", "tab": params.get("tab", "devices")}
    elif action == "android.open_feature":
        _stable, kind, value = ANDROID_FEATURES[params["feature"]]
        target = {"kind": kind, "value": value}
    else:
        target = {"kind": action.rsplit("_", 1)[-1], "value": next(iter(params.values()))}
    return {"platform": ACTIONS[action].platform, "action": action, "target": target}
