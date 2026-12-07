"""Configurable brain profiles: which local model, context size, answer length and thinking each kind of request uses.

A profile is a small, validated record kept in the settings (`brain_profiles`, only what the user changed) next to the
active profile (`active_brain_profile`, default "auto"). `resolve()` turns the active profile and the request's
context into one immutable `Resolution` that runtime.build uses for the LOCAL brain. With nothing configured, "auto"
resolves to the everyday model with the Performance preset's context and answer length, exactly as before.

Profiles never widen what a model may do: tools are still decided by model_trust (non-official models are chat-only)
and by the broker. "auto" is a router, not a model, and never picks the community or custom profile by itself.
"""

import re
import threading
import time
from dataclasses import dataclass

from . import community_catalog, model_catalog, model_import, state
from .branding import ASSISTANT_NAME

PROFILE_NAMES = ("reflex", "lite", "voice", "balanced", "coding", "deep", "community", "custom")
ACTIVE_SETTING = "active_brain_profile"
PROFILES_SETTING = "brain_profiles"
AUTO = "auto"
EXPERIMENTAL = ("community", "custom")

# The one place the fallback models live (used only when the catalog has no recommendation for this PC).
FALLBACK_MODEL = "qwen3.5:9b"
FALLBACK_LITE_MODEL = "qwen3.5:2b"
# The one place the Voice profile's default model is decided. None = the everyday model, until the owner's benchmark
# picks a better one. Change it here (or per PC in Models > Profiles).
VOICE_DEFAULT_MODEL = "qwen3.5:4b"  # chosen by the 2026-12-04 benchmark (docs/intelligence/VOICE_MODEL_BENCHMARKS.md)

CONTEXT_CHOICES = (1024, 2048, 4096, 8192, 16384, 32768)
MAX_TOKEN_RANGE = (64, 8192)
KEEP_ALIVE_CHOICES = ("", "5m", "10m", "30m", "1h")
PURPOSE_LIMIT = 160
REFLEX_ANSWER = "Reflex mode only does fixed commands."

# model None: the profile's default model (see default_model). num_ctx/max_tokens None: follow Performance (eco,
# balanced, performance in Settings). keep_alive "": Ollama's keep-alive setting.
DEFAULTS = {
    "reflex": {"model": None, "num_ctx": None, "max_tokens": None, "think": False, "keep_alive": "",
               "purpose": "No language model: only the fixed, instant commands run."},
    "lite": {"model": None, "num_ctx": 2048, "max_tokens": 512, "think": False, "keep_alive": "",
             "purpose": "A small model for PCs that cannot run the everyday one comfortably."},
    "voice": {"model": VOICE_DEFAULT_MODEL, "num_ctx": None, "max_tokens": None, "think": False, "keep_alive": "",
              "purpose": f"Spoken conversation and {ASSISTANT_NAME} Live: short, quick replies."},
    "balanced": {"model": None, "num_ctx": None, "max_tokens": None, "think": False, "keep_alive": "",
                 "purpose": "The everyday model you chose in Models."},
    "coding": {"model": None, "num_ctx": 8192, "max_tokens": 2048, "think": False, "keep_alive": "",
               "purpose": "Programming questions and code help."},
    "deep": {"model": None, "num_ctx": 8192, "max_tokens": 2048, "think": True, "keep_alive": "",
             "purpose": "Hard problems; uses the Colibri deep brain when you have set it up."},
    "community": {"model": None, "num_ctx": None, "max_tokens": None, "think": False, "keep_alive": "",
                  "purpose": "Experimental: a community model you chose. Chat-only unless you allow tools."},
    "custom": {"model": None, "num_ctx": None, "max_tokens": None, "think": False, "keep_alive": "",
               "purpose": "Experimental: a model you imported. Chat-only unless you allow tools."},
}
FIELDS = tuple(DEFAULTS["balanced"])

CODING = re.compile(
    r"\b(code|coding|function|bug|debug|refactor|compile|regex|sql|stack ?trace|exception|algorithm|snippet|"
    r"unit tests?|python|javascript|typescript|java|c\+\+|rust|golang|html|css|api endpoint|implement|"
    r"write (?:a |an |the )?(?:script|program|class|method|query))\b", re.I)


class BrainProfileError(ValueError):
    """A profile change was refused; the message is a plain sentence."""


class ReflexOnly(RuntimeError):
    """The Reflex profile is active: nothing may call a language model."""


@dataclass(frozen=True)
class Resolution:
    profile: str          # the profile that runs (never "auto")
    requested: str        # what was asked for: "auto" or a profile name
    model: str | None     # an installed Ollama tag; None for reflex
    num_ctx: int | None   # None: the Performance preset
    max_tokens: int | None
    think: bool
    keep_alive: str
    reflex: bool
    reason: str

    def engine_options(self, performance_ctx):
        """Keyword arguments for models.make_engine, or {} when the shared Performance engine is exactly right."""
        options = {}
        if self.num_ctx is not None and self.num_ctx != performance_ctx:
            options["num_ctx"] = self.num_ctx
        if self.think:
            options["think"] = True
        if self.keep_alive:
            options["keep_alive"] = self.keep_alive
        return options


# ------------------------------------------------------------------------------------------ what is installed
_cache = {"installed": (float("-inf"), None), "hw": (float("-inf"), None)}
_cache_lock = threading.Lock()
CACHE_SECONDS = 30
HARDWARE_SECONDS = 600


def installed_tags(*, fresh=False):
    """The Ollama tags with real local weights (the same eligibility as the engine). Raises when Ollama is down."""
    with _cache_lock:
        at, value = _cache["installed"]
        if not fresh and value is not None and time.monotonic() - at < CACHE_SECONDS:
            return value
    from . import tools_misc

    items = tools_misc._ollama("/api/tags")["models"]
    if not isinstance(items, list):
        raise ValueError("unexpected model list from Ollama")
    value = frozenset(item["name"] for item in items if isinstance(item, dict) and isinstance(item.get("name"), str)
                      and isinstance(item.get("size"), (int, float)) and item["size"] > 0
                      and not item.get("remote_model") and not item.get("remote_host"))
    with _cache_lock:
        _cache["installed"] = (time.monotonic(), value)
    return value


def _installed_or_none():
    try:
        return installed_tags()
    except Exception:  # noqa: BLE001 - not knowing what is installed must not stop a turn
        return None


def forget_cache():
    with _cache_lock:
        _cache["installed"] = (float("-inf"), None)
        _cache["hw"] = (float("-inf"), None)


# ----------------------------------------------------------------------------------------- model classification
def is_official(tag):
    """In the bundled, supported catalog (the same test as model_trust.is_official; this module never touches trust)."""
    return isinstance(tag, str) and model_catalog.by_tag(tag) is not None


def community_tags(settings=None):
    tags = {entry.get("ollama_tag") for entry in community_catalog.models() if entry.get("ollama_tag")}
    chosen = (settings or {}).get("community_ollama_model")
    if isinstance(chosen, str) and community_catalog.by_tag(chosen) is not None:
        tags.add(chosen)
    return tags


def imported_tags():
    return {item["tag"] for item in model_import.records() if item["kind"] in ("gguf", "ollama")}


def tools_in_catalog(tag):
    """False for an official model the catalog says cannot call tools (it then runs chat-only)."""
    entry = model_catalog.by_tag(tag)
    return entry is None or (entry.get("capabilities") or {}).get("tools") is not False


def local_model_allowed(tag):
    """May the local engine run this tag at all: official catalog, community catalog or an import."""
    return isinstance(tag, str) and (is_official(tag) or community_catalog.by_tag(tag) is not None
                                     or model_import.by_tag(tag) is not None)


# --------------------------------------------------------------------------------------------- defaults/config
def _hardware(settings):
    with _cache_lock:
        at, value = _cache["hw"]
        if value is not None and time.monotonic() - at < HARDWARE_SECONDS:
            return value
    from . import hardware

    value = hardware.inventory(settings)
    with _cache_lock:
        _cache["hw"] = (time.monotonic(), value)
    return value


def recommended_model(purpose, settings=None):
    """The catalog's first recommendation for this PC, else the fallback."""
    fallback = FALLBACK_LITE_MODEL if purpose == "lite" else FALLBACK_MODEL
    try:
        from . import recommend

        entries = model_catalog.load().get("models", [])
        hw = _hardware(settings or state.load_settings())
        ranked = recommend.recommend(entries, hw, purpose=purpose, limit=1)
        entry = next((item for item in entries if ranked and item["id"] == ranked[0]["id"]), None)
        tag = ((entry or {}).get("engines") or {}).get("ollama", {}).get("tag")
        return tag or fallback
    except Exception:  # noqa: BLE001 - never block on the hardware probe
        return fallback


def default_model(profile, settings=None):
    """The model a profile uses while the user has not chosen one. None for reflex."""
    settings = settings if settings is not None else state.load_settings()
    if profile == "reflex":
        return None
    if profile == "community":
        chosen = settings.get("community_ollama_model")
        return chosen if isinstance(chosen, str) and chosen else None
    if profile == "custom":
        return None
    if profile in ("balanced", "voice"):
        from .model_choice import everyday_model

        return everyday_model(settings)
    return recommended_model("lite" if profile == "lite" else profile, settings)


def _stored(settings):
    saved = (settings or {}).get(PROFILES_SETTING)
    return saved if isinstance(saved, dict) else {}


def get(profile, settings=None):
    """The profile's effective config: defaults, then the user's saved changes (only valid keys)."""
    if profile not in PROFILE_NAMES:
        raise BrainProfileError("Unknown brain profile.")
    settings = settings if settings is not None else state.load_settings()
    config = dict(DEFAULTS[profile])
    saved = _stored(settings).get(profile)
    if isinstance(saved, dict):
        config.update({key: value for key, value in saved.items() if key in FIELDS})
    return config


def list_profiles(settings=None):
    settings = settings if settings is not None else state.load_settings()
    return {name: get(name, settings) for name in PROFILE_NAMES}


def active(settings=None):
    settings = settings if settings is not None else state.load_settings()
    name = settings.get(ACTIVE_SETTING)
    return name if name == AUTO or name in PROFILE_NAMES else AUTO


# --------------------------------------------------------------------------------------------------- validation
def validate(profile, config, *, installed, settings=None):
    """The cleaned config (unknown keys dropped) or BrainProfileError with a plain sentence. `installed` is the set
    of local Ollama tags; a model must be one of them."""
    if profile not in PROFILE_NAMES:
        raise BrainProfileError("Unknown brain profile.")
    if not isinstance(config, dict):
        raise BrainProfileError("Send the profile settings as an object.")
    settings = settings if settings is not None else state.load_settings()
    clean = {key: config[key] for key in FIELDS if key in config}

    if "num_ctx" in clean and clean["num_ctx"] is not None:
        if type(clean["num_ctx"]) is not int or clean["num_ctx"] not in CONTEXT_CHOICES:
            raise BrainProfileError("Choose a context size from " + ", ".join(str(n) for n in CONTEXT_CHOICES) + ".")
    if "max_tokens" in clean and clean["max_tokens"] is not None:
        low, high = MAX_TOKEN_RANGE
        if type(clean["max_tokens"]) is not int or not low <= clean["max_tokens"] <= high:
            raise BrainProfileError(f"Answer length must be a whole number from {low} to {high}.")
    if "think" in clean and type(clean["think"]) is not bool:
        raise BrainProfileError("Thinking must be on or off.")
    if "keep_alive" in clean:
        if clean["keep_alive"] is None:
            clean["keep_alive"] = ""
        if clean["keep_alive"] not in KEEP_ALIVE_CHOICES:
            raise BrainProfileError("Keep loaded for must be one of: default, 5m, 10m, 30m, 1h.")
    if "purpose" in clean:
        if not isinstance(clean["purpose"], str) or len(clean["purpose"]) > PURPOSE_LIMIT:
            raise BrainProfileError(f"The purpose line must be text of up to {PURPOSE_LIMIT} characters.")
        clean["purpose"] = clean["purpose"].strip()

    if profile == "reflex":
        clean["model"] = None
        clean.update(num_ctx=None, max_tokens=None, think=False)
        return clean
    model = clean.get("model")
    if model in (None, ""):
        clean["model"] = None
        return clean
    if not isinstance(model, str):
        raise BrainProfileError("Choose a model by its tag.")
    if profile == "community":
        if model not in community_tags(settings):
            raise BrainProfileError("Choose a model from the community catalog.")
    elif profile == "custom":
        if model not in imported_tags():
            raise BrainProfileError("Choose a model you imported.")
    elif not is_official(model):
        raise BrainProfileError("This profile can only use the official models. Use the Community or Custom profile "
                                "for experimental ones.")
    if model not in installed:
        raise BrainProfileError("Install this model before using it.")
    return clean


def set_profile(profile, config, *, installed, settings=None):
    settings = settings if settings is not None else state.load_settings()
    clean = validate(profile, config, installed=installed, settings=settings)
    saved = {name: dict(value) for name, value in _stored(settings).items() if isinstance(value, dict)}
    saved[profile] = {**saved.get(profile, {}), **clean}
    state.save_settings({PROFILES_SETTING: saved})
    return get(profile, state.load_settings())


def activate(profile, *, installed=None, settings=None):
    settings = settings if settings is not None else state.load_settings()
    if profile != AUTO and profile not in PROFILE_NAMES:
        raise BrainProfileError("Unknown brain profile.")
    if profile in EXPERIMENTAL and installed is not None:
        problem = problem_for(profile, installed, settings)
        if problem:
            raise BrainProfileError(problem)
    # Activating never writes a trust grant: tools for a non-official model stay with model_trust.
    state.save_settings({ACTIVE_SETTING: profile})
    return profile


def reset(profile, settings=None):
    if profile not in PROFILE_NAMES:
        raise BrainProfileError("Unknown brain profile.")
    settings = settings if settings is not None else state.load_settings()
    saved = {name: value for name, value in _stored(settings).items() if name != profile}
    changes = {PROFILES_SETTING: saved}
    if active(settings) == profile:
        changes[ACTIVE_SETTING] = AUTO
    state.save_settings(changes)
    return get(profile, state.load_settings())


def problem_for(profile, installed, settings=None):
    """A plain sentence when this profile cannot run now, else None."""
    settings = settings if settings is not None else state.load_settings()
    if profile == "reflex":
        return None
    config = get(profile, settings)
    model = config["model"] or default_model(profile, settings)
    if profile == "deep" and _colibri_ready(settings):
        return None
    if not model:
        return "Pick a model for this profile first."
    if profile == "community" and model not in community_tags(settings):
        return "Choose a model from the community catalog."
    if profile == "custom" and model not in imported_tags():
        return "Choose a model you imported."
    if profile not in EXPERIMENTAL and not is_official(model) and config["model"]:
        return "This profile can only use the official models."
    if installed is not None and model not in installed:
        return f"{model} is not installed."
    return None


def _colibri_ready(settings):
    from . import models

    return models.deep_brain_ready(settings)


# ----------------------------------------------------------------------------------------------------- resolving
def pc_fits_balanced(settings=None):
    """Whether this PC can run the everyday model. Unknown counts as yes (nothing changes)."""
    settings = settings if settings is not None else state.load_settings()
    try:
        from . import recommend

        entry = model_catalog.by_tag(default_model("balanced", settings))
        if entry is None:
            return True
        result = recommend.classify(entry, _hardware(settings), installed=True)
        return result["class"] in recommend._USABLE
    except Exception:  # noqa: BLE001
        return True


def _make(profile, requested, config, model, reason, performance):
    reflex = profile == "reflex"
    return Resolution(profile, requested, None if reflex else model, config["num_ctx"], config["max_tokens"],
                      bool(config["think"]), config["keep_alive"] or "", reflex, reason)


def _usable(profile, config, settings, installed, *, auto):
    """(model, problem): the model this profile would run now, or why it cannot."""
    model = config["model"]
    default = model is None
    if default:
        model = default_model(profile, settings)
    if not model:
        return None, "no model is chosen for it"
    if auto and not is_official(model) and profile not in ("balanced", "voice"):
        return None, "auto only uses official models"
    if profile in ("balanced", "voice") and default:
        return model, None  # the everyday model, as always: no extra checks, nothing new is run
    if installed is not None and model not in installed:
        return None, f"{model} is not installed"
    return model, None


def resolve(profile=None, *, prompt="", spoken=False, deep=False, fixed=False, settings=None, performance=None):
    """Which profile and model run this request. `profile` is the active profile ("auto" or a name)."""
    settings = settings if settings is not None else state.load_settings()
    requested = profile or active(settings)
    if requested != AUTO and requested not in PROFILE_NAMES:
        requested = AUTO
    installed = None

    def installed_now():
        nonlocal installed
        if installed is None:
            installed = _installed_or_none() or False
        return installed or None

    def build(name, reason, *, auto):
        config = get(name, settings)
        if name == "reflex":
            return _make(name, requested, config, None, reason, performance)
        model, problem = _usable(name, config, settings, installed_now() if _needs_inventory(name, config) else None,
                                 auto=auto)
        if model is None:
            return None, problem
        return _make(name, requested, config, model, reason, performance)

    if requested != AUTO:
        result = build(requested, f"You chose the {requested} profile.", auto=False)
        if not isinstance(result, tuple):
            return result
        fallback = build("balanced", "", auto=True)
        return _again(fallback, requested, f"The {requested} profile can't run ({result[1]}), so balanced was used.")

    # auto: a router. It never picks community or custom.
    if deep:
        target, why = "deep", "You asked for the deep brain."
    elif fixed:
        target, why = "reflex", "This is a fixed command; no language model is needed."
    elif spoken:
        target, why = "voice", "This is a spoken conversation."
    elif prompt and CODING.search(prompt):
        target, why = "coding", "This looks like a coding request."
    else:
        target, why = "balanced", "A normal request."
    if target in ("voice", "balanced") and get(target, settings)["model"] is None \
            and not pc_fits_balanced(settings):
        target, why = "lite", "This PC cannot run the everyday model comfortably."
    result = build(target, why, auto=True)
    if isinstance(result, tuple):
        fallback = build("balanced", "", auto=True)
        return _again(fallback, AUTO, f"{why} The {target} profile can't run ({result[1]}), so balanced was used.")
    return result


def _needs_inventory(name, config):
    return not (name in ("balanced", "voice") and config["model"] is None)


def _again(resolution, requested, reason):
    if isinstance(resolution, tuple):  # even balanced is unusable: the everyday model, as before
        from .model_choice import everyday_model

        config = get("balanced")
        return _make("balanced", requested, config, everyday_model(state.load_settings()), reason, None)
    return Resolution(resolution.profile, requested, resolution.model, resolution.num_ctx, resolution.max_tokens,
                      resolution.think, resolution.keep_alive, resolution.reflex, reason)


def describe_auto(settings=None):
    """What auto would pick for an ordinary typed request on this PC, and why (for the Brains tab)."""
    result = resolve(AUTO, settings=settings)
    return {"profile": result.profile, "model": result.model, "reason": result.reason}


def view(installed, settings=None):
    """Everything the Brains tab shows: profiles, the active one, what auto picks, per-profile validity."""
    settings = settings if settings is not None else state.load_settings()
    profiles = {}
    for name in PROFILE_NAMES:
        config = get(name, settings)
        problem = problem_for(name, installed, settings)
        profiles[name] = {**config, "name": name, "effective_model": config["model"] or default_model(name, settings),
                          "valid": problem is None, "problem": problem,
                          "experimental": name in EXPERIMENTAL, "chat_only_by_default": name in EXPERIMENTAL}
    return {"profiles": profiles, "active": active(settings), "auto": describe_auto(settings),
            "context_choices": list(CONTEXT_CHOICES), "max_tokens_range": list(MAX_TOKEN_RANGE),
            "keep_alive_choices": list(KEEP_ALIVE_CHOICES)}
