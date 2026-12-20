"""Brain roles (Intelligence 2.0, M4): which local model does which job on this PC, and with what engine options.

Six roles: fast (instant local brain), chat (general conversation), deep (planning and reasoning), coder, vision and
verifier. `route()` is pure: it looks at the task, the settings, the hardware and the installed models and returns a
`Selection` with a plain-language reason. It never builds an engine, loads a model or calls a provider; the caller does
that (and the permission broker still gates every tool call).

Rules that hold for every route:
  * Local first, never a paid API. Claude Code or Codex are used only when the owner picked one (`brain_external`,
    default off), strict local-only mode is off, the owner's local model choice is not pinned, the request carries no
    private hint (runtime.PRIVATE_HINTS), every tool in play is runtime.CLOUD_SAFE_TOOLS, the context is not marked
    private, and the owner's consent for that provider is on record (`brain_external_consent`). Any doubt stays local.
  * Only official models are ever picked automatically. A model that is not official stays chat-only
    (model_trust.level) and is never chosen where tools are needed. The owner's pinned model (model_choice) wins.
  * Nothing here changes behaviour while the flag `brain_roles` is off (the default): `maybe_route` returns None and
    no runtime path imports this module.

Context budgeting (`context_budget`), all sizes in MiB:
    avail      = VRAM - reserved                     (reserved = Windows and other apps, default 700)
    fixed      = weights + overhead                  (overhead = 300 + 6 % of the weights: compute graph, buffers)
    kv_token   = attn_layers * n_kv_heads * (key_len + value_len) * bytes_per_element
                 attn_layers = ceil(layers / full_attention_interval) (hybrid models cache keys only on some layers)
                 bytes_per_element: f16 2, q8_0 1.0625, q4_0 0.5625 (the cache type is a SERVER setting, see below)
                 unknown architecture: a conservative 20 KiB per billion parameters per token (about 160 KiB for 8B)
    num_ctx    = floor( (avail - fixed) * (1 - margin) / kv_token ), margin 15 %, then snapped DOWN to a choice in
                 brain_profiles.CONTEXT_CHOICES and capped by the model's own limit and CONTEXT_CAP.
Fewer than 2048 tokens left, or weights that do not fit: partial offload. The GPU share of the weights is
(avail - overhead - kv(MIN_CTX)) / weights, `num_gpu` = that share of the layers (when the layer count is known), and
the rest must fit in system RAM with RAM_RESERVE_MIB left over; otherwise the model is not usable here.
`num_gpu` and the KV-cache type are ADVISORY: models.make_engine only applies num_ctx, think and keep_alive today, and
Ollama's KV-cache type and flash attention are server environment variables (OLLAMA_KV_CACHE_TYPE,
OLLAMA_FLASH_ATTENTION), not per-request options. They are reported so the owner or a later lane can apply them.

Dynamic loading (`loading_plan`): one BIG model (weights over BIG_FRACTION of the VRAM) is resident at a time on an
8 GB card; before a different big model loads, the current big one is unloaded. A small fast model stays resident only
when it still fits next to the target.
"""

import ast
import json
import math
import re
from dataclasses import dataclass, field

ROLES = ("fast", "chat", "deep", "coder", "vision", "verifier")
FLAG = "brain_roles"
EXTERNAL_SETTING = "brain_external"            # "" (off, default) | "claude_code" | "codex"
EXTERNAL_CONSENT_SETTING = "brain_external_consent"  # {"provider": "...", "since": "..."}, written by the owner only
EXTERNAL_PROVIDERS = ("claude_code", "codex")
KV_TYPE_SETTING = "brain_kv_cache_type"        # what the Ollama SERVER was started with (default f16)

_MIB = 1024 * 1024
RESERVED_VRAM_MIB = 700
OVERHEAD_BASE_MIB = 300
OVERHEAD_FRACTION = 0.06
MARGIN = 0.15
MIN_CTX = 2048
CONTEXT_CAP = 32768
RAM_RESERVE_MIB = 3072
BIG_FRACTION = 0.45
FAST_MAX_BYTES = 3.6e9
DEFAULT_KV_KIB_PER_B_PARAMS = 20.0
KV_BYTES = {"f16": 2.0, "q8_0": 1.0625, "q4_0": 0.5625}
CONTEXT_CHOICES = (1024, 2048, 4096, 8192, 16384, 32768)   # mirrors brain_profiles.CONTEXT_CHOICES (checked by a test)
KEEP_ALIVE_SMALL, KEEP_ALIVE_BIG = "30m", "5m"

TASK_ALIASES = {
    "fast": "fast", "instant": "fast", "reflex": "fast", "voice": "fast", "quick": "fast",
    "chat": "chat", "conversation": "chat", "talk": "chat", "balanced": "chat",
    "deep": "deep", "plan": "deep", "planning": "deep", "reason": "deep", "reasoning": "deep", "complex": "deep",
    "coder": "coder", "code": "coder", "coding": "coder", "program": "coder",
    "vision": "vision", "image": "vision", "screen": "vision", "ocr": "vision",
    "verifier": "verifier", "verify": "verifier", "check": "verifier", "judge": "verifier",
}
CODER_NAME = re.compile(r"coder|codestral|starcoder|deepseek-coder|codellama|codegemma|\bcode", re.I)


# ----------------------------------------------------------------------------------------------- data classes
@dataclass(frozen=True)
class ModelInfo:
    tag: str
    size_bytes: int = 0
    params_b: float | None = None
    quant: str = ""
    family: str = ""
    capabilities: tuple = ()
    n_layers: int | None = None
    n_kv_heads: int | None = None
    key_len: int | None = None
    value_len: int | None = None
    attn_interval: int = 1
    max_ctx: int | None = None
    digest: str = ""
    size_estimated: bool = False


@dataclass(frozen=True)
class ContextBudget:
    num_ctx: int | None
    num_gpu: int | None          # layers on the GPU; None = let Ollama decide (all, or layer count unknown)
    fits_vram: bool
    usable: bool
    kv_bytes_per_token: float
    kv_source: str               # "architecture" | "default"
    reason: str


@dataclass(frozen=True)
class Selection:
    role: str
    model: str | None
    engine: str                  # ollama | colibri | claude_code | codex | deterministic | none
    options: dict = field(default_factory=dict)       # num_ctx, num_gpu, keep_alive, think
    applied: tuple = ()          # the option names models.make_engine applies today
    kv_cache_type: str = "f16"   # advisory, server-level
    quant_preference: str = ""
    reason: str = ""
    local: bool = True
    tools_allowed: bool = False
    unload: tuple = ()
    deterministic_first: bool = False
    warnings: tuple = ()

    def engine_kwargs(self):
        """Only what models.make_engine accepts and applies today."""
        return {key: value for key, value in self.options.items() if key in self.applied}


@dataclass(frozen=True)
class LoadPlan:
    unload: tuple
    keep: tuple
    reason: str


@dataclass(frozen=True)
class Verification:
    passed: bool | None          # None: could not be decided
    decided_by: str              # deterministic | model | undecided
    failed: tuple = ()
    reason: str = ""


# ------------------------------------------------------------------------------------------- model information
def _params_from_tag(tag):
    found = re.search(r"(\d+(?:\.\d+)?)\s*b\b", str(tag).lower())
    return float(found.group(1)) if found else None


def _params_from_label(label):
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([MB])\s*", str(label or ""), re.I)
    if not found:
        return None
    return float(found.group(1)) / (1000 if found.group(2).upper() == "M" else 1)


def coerce_model(item):
    """A ModelInfo from a ModelInfo, a /api/tags row (optionally with a "model_info" dict from /api/show), or a tag."""
    if isinstance(item, ModelInfo):
        return item
    if isinstance(item, str):
        params = _params_from_tag(item)
        size = int(params * 0.62e9) if params else 0   # about Q4_K_M; marked as an estimate
        return ModelInfo(item, size, params, size_estimated=True)
    if not isinstance(item, dict) or not isinstance(item.get("name") or item.get("tag"), str):
        raise ValueError("unrecognised model entry")
    tag = item.get("name") or item.get("tag")
    details = item.get("details") or {}
    info = item.get("model_info") or {}
    family = details.get("family") or info.get("general.architecture") or ""

    def arch(key, default=None):
        value = info.get(f"{family}.{key}", info.get(f"{info.get('general.architecture', family)}.{key}", default))
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else default

    heads, kv_heads = arch("attention.head_count"), arch("attention.head_count_kv")
    embed = arch("embedding_length")
    key_len = arch("attention.key_length") or (embed // heads if embed and heads else None)
    value_len = arch("attention.value_length") or key_len
    params = _params_from_label(details.get("parameter_size"))
    if params is None and isinstance(info.get("general.parameter_count"), (int, float)):
        params = info["general.parameter_count"] / 1e9
    size = item.get("size")
    return ModelInfo(
        tag=tag, size_bytes=int(size) if isinstance(size, (int, float)) and size > 0 else 0,
        params_b=params or _params_from_tag(tag), quant=str(details.get("quantization_level") or ""),
        family=str(family), capabilities=tuple(item.get("capabilities") or ()),
        n_layers=int(arch("block_count")) if arch("block_count") else None,
        n_kv_heads=int(kv_heads) if kv_heads else None, key_len=int(key_len) if key_len else None,
        value_len=int(value_len) if value_len else None,
        attn_interval=max(1, int(arch("full_attention_interval", 1) or 1)),
        max_ctx=int(arch("context_length")) if arch("context_length") else None, digest=str(item.get("digest") or ""))


# ------------------------------------------------------------------------------------------- hardware reading
def memory_budget(hardware):
    """(vram_total_mib, vram_free_mib, ram_available_mib); a value is None when unknown. Accepts a
    hardware.inventory() snapshot or a plain {"vram_gb", "vram_free_gb", "ram_available_gb"} dict."""
    hardware = hardware or {}
    vram = free = ram = None
    gpus = hardware.get("gpus")
    if isinstance(gpus, list) and gpus:
        index = hardware.get("primary_gpu")
        gpu = gpus[index] if isinstance(index, int) and 0 <= index < len(gpus) else gpus[0]
        if gpu.get("dedicated_vram_gb"):
            vram = gpu["dedicated_vram_gb"] * 1024
        if gpu.get("free_vram_gb") is not None:
            free = gpu["free_vram_gb"] * 1024
    if hardware.get("vram_gb") is not None:
        vram = hardware["vram_gb"] * 1024
    if hardware.get("vram_free_gb") is not None:
        free = hardware["vram_free_gb"] * 1024
    mem = hardware.get("memory") or {}
    available = mem.get("available_gb", hardware.get("ram_available_gb"))
    if available is not None:
        ram = available * 1024
    return vram, free, ram


# ------------------------------------------------------------------------------------------ context budgeting
def kv_bytes_per_token(info, kv_type="f16"):
    """(bytes per token, source). See the module docstring for the formula."""
    per_element = KV_BYTES.get(kv_type, KV_BYTES["f16"])
    if info.n_layers and info.n_kv_heads and info.key_len and info.value_len:
        layers = math.ceil(info.n_layers / max(1, info.attn_interval))
        return layers * info.n_kv_heads * (info.key_len + info.value_len) * per_element, "architecture"
    params = info.params_b or 8.0
    return DEFAULT_KV_KIB_PER_B_PARAMS * 1024 * params * (per_element / 2.0), "default"


def snap_context(tokens):
    """The largest allowed context size that is <= tokens, or None below the smallest."""
    fits = [choice for choice in CONTEXT_CHOICES if choice <= tokens]
    return fits[-1] if fits else None


def context_budget(info, vram_mib, ram_mib=None, *, kv_type="f16", reserved_mib=RESERVED_VRAM_MIB, margin=MARGIN):
    """The largest num_ctx that fits this model on this PC with a safety margin (formula in the module docstring)."""
    per_token, source = kv_bytes_per_token(info, kv_type)
    weights = info.size_bytes / _MIB
    if vram_mib is None or weights <= 0:
        return ContextBudget(None, None, False, False, per_token, source,
                             "Memory or model size unknown: nothing was computed, so Ollama's own defaults apply.")
    avail = max(0.0, vram_mib - reserved_mib)
    overhead = OVERHEAD_BASE_MIB + OVERHEAD_FRACTION * weights
    cap = min(CONTEXT_CAP, info.max_ctx or CONTEXT_CAP)
    if weights + overhead <= avail:
        tokens = (avail - weights - overhead) * (1 - margin) * _MIB / per_token
        ctx = snap_context(min(tokens, cap))
        if ctx is not None and ctx >= MIN_CTX:
            return ContextBudget(ctx, None, True, True, per_token, source,
                                 f"Fits the GPU: {weights:.0f} MiB weights, {ctx} tokens of context "
                                 f"({per_token / 1024:.0f} KiB per token, {source} estimate).")
    # partial offload: some layers stay on the CPU
    kv_min = MIN_CTX * per_token / _MIB
    gpu_room = avail - overhead - kv_min
    share = max(0.0, min(1.0, gpu_room / weights))
    cpu_weights = weights * (1 - share) + OVERHEAD_BASE_MIB
    if ram_mib is not None and cpu_weights > max(0.0, ram_mib - RAM_RESERVE_MIB):
        return ContextBudget(None, None, False, False, per_token, source,
                             f"Does not fit: {cpu_weights:.0f} MiB would have to live in system RAM but only "
                             f"{max(0.0, ram_mib - RAM_RESERVE_MIB):.0f} MiB is free after the reserve.")
    layers = int(info.n_layers * share) if info.n_layers else None
    if share <= 0.0:
        layers = 0 if info.n_layers else None
    return ContextBudget(MIN_CTX, layers, False, True, per_token, source,
                         f"Partial offload: about {share * 100:.0f}% of the weights on the GPU, the rest in RAM "
                         f"(slower); context kept at {MIN_CTX}.")


def is_big(info, vram_mib):
    return bool(vram_mib) and info.size_bytes / _MIB > BIG_FRACTION * vram_mib


def loading_plan(target, loaded, vram_mib, *, reserved_mib=RESERVED_VRAM_MIB):
    """What to unload before `target` loads. `loaded` are ModelInfo/tags currently resident in Ollama."""
    target = coerce_model(target)
    resident = [coerce_model(item) for item in loaded or ()]
    if any(item.tag == target.tag for item in resident):
        return LoadPlan((), tuple(i.tag for i in resident), "Already loaded.")
    if vram_mib is None:
        return LoadPlan(tuple(i.tag for i in resident), (), "GPU memory unknown: one model at a time.")
    avail = max(0.0, vram_mib - reserved_mib)
    need = target.size_bytes / _MIB * (1 + OVERHEAD_FRACTION) + OVERHEAD_BASE_MIB
    unload, keep, used = [], [], need
    # big models go first, then small ones only while they still fit next to the target
    for item in sorted(resident, key=lambda i: -i.size_bytes):
        footprint = item.size_bytes / _MIB * (1 + OVERHEAD_FRACTION) + OVERHEAD_BASE_MIB
        if is_big(item, vram_mib) or used + footprint > avail:
            unload.append(item.tag)
        else:
            keep.append(item.tag)
            used += footprint
    why = ("Unload " + ", ".join(unload) + " first: one big model at a time.") if unload else \
        "Nothing needs to be unloaded."
    return LoadPlan(tuple(unload), tuple(keep), why)


# ------------------------------------------------------------------------------------------- the privacy gate
def external_gate(prompt, settings, *, tools=(), private_context=False):
    """(provider or None, reason). Claude Code or Codex only with every condition met; otherwise None and why."""
    from .. import model_choice, strict_local

    provider = (settings or {}).get(EXTERNAL_SETTING) or ""
    if provider not in EXTERNAL_PROVIDERS:
        return None, "No external coding agent is selected."
    if strict_local.enabled(settings):
        return None, strict_local.SENTENCE
    if model_choice.local_choice_pinned(settings):
        return None, "Your pinned local model keeps every request on this PC."
    if private_context:
        return None, "The context is private, so it stays local."
    from .. import runtime

    if runtime.PRIVATE_HINTS.search(prompt or ""):
        return None, "The request looks private, so it stays local."
    outside = [name for name in tools if name not in runtime.CLOUD_SAFE_TOOLS]
    if outside:
        return None, f"The tool {outside[0]} can reveal personal data, so it stays local."
    consent = settings.get(EXTERNAL_CONSENT_SETTING) or {}
    if not isinstance(consent, dict) or consent.get("provider") != provider or not consent.get("since"):
        return None, f"There is no recorded consent to send requests to {provider}."
    return provider, f"{provider} was chosen by you and consent is on record."


# ---------------------------------------------------------------------------------------------------- routing
def enabled(settings):
    return bool((settings or {}).get(FLAG))


def maybe_route(*args, **kwargs):
    """route() only when the flag is on; None otherwise (the caller keeps its existing behaviour)."""
    settings = args[2] if len(args) > 2 else kwargs.get("settings")
    return route(*args, **kwargs) if enabled(settings) else None


def resolve_role(task_kind, prompt=""):
    role = TASK_ALIASES.get(str(task_kind or "").strip().lower())
    if role:
        return role
    from .. import brain_profiles

    return "coder" if brain_profiles.CODING.search(prompt or "") else "chat"


def _trust(info):
    from .. import model_trust

    try:
        return model_trust.level(info.tag, info.digest or "")
    except Exception:  # noqa: BLE001 - unknown trust means chat-only
        return model_trust.CHAT_ONLY


def _eligible(infos, *, needs_tools, automatic=True):
    from .. import model_trust, models

    keep = []
    for info in infos:
        if any(part == "cloud" or part.endswith("-cloud") for part in info.tag.split(":")):
            continue
        try:
            if not models.local_model_allowed(info.tag):
                continue
        except Exception:  # noqa: BLE001
            continue
        official = model_trust.is_official(info.tag)
        if automatic and not official:
            continue
        if needs_tools and _trust(info) not in (model_trust.STANDARD, model_trust.TOOLS):
            continue
        if needs_tools and info.capabilities and "tools" not in info.capabilities:
            continue
        keep.append(info)
    return keep


def _profile_model(profile, settings):
    from .. import brain_profiles

    try:
        return brain_profiles.get(profile, settings).get("model")
    except Exception:  # noqa: BLE001
        return None


def _budget_for(info, hardware, settings):
    vram, _, ram = memory_budget(hardware)
    kv = (settings or {}).get(KV_TYPE_SETTING)
    return context_budget(info, vram, ram, kv_type=kv if kv in KV_BYTES else "f16")


def _rank_key(info, budget, hardware):
    vram = memory_budget(hardware)[0]
    return (budget.usable, budget.fits_vram, info.params_b or 0.0, -info.size_bytes)


def _choose(role, candidates, settings, hardware):
    """The candidate for a role among eligible models; (info, why) or (None, why)."""
    if not candidates:
        return None, "no eligible installed model"
    scored = [(info, _budget_for(info, hardware, settings)) for info in candidates]
    usable = [(i, b) for i, b in scored if b.usable] or scored
    if role == "fast":
        small = [(i, b) for i, b in usable if 0 < i.size_bytes <= FAST_MAX_BYTES and b.fits_vram]
        if small:
            info = max(small, key=lambda p: (p[0].params_b or 0, -p[0].size_bytes))[0]
            return info, "the largest installed model that stays small enough to remain resident"
        info = min(usable, key=lambda p: p[0].size_bytes or 10**15)[0]
        return info, "the smallest eligible installed model"
    if role == "coder":
        coders = [(i, b) for i, b in usable if CODER_NAME.search(i.tag)]
        if coders:
            return max(coders, key=lambda p: _rank_key(p[0], p[1], hardware))[0], "a coding model"
        why = "no coding model is installed, so the best general model"
    elif role == "vision":
        seeing = [(i, b) for i, b in usable if "vision" in i.capabilities]
        if not seeing:
            return None, "no installed model reports vision"
        return max(seeing, key=lambda p: _rank_key(p[0], p[1], hardware))[0], "the best installed vision model"
    elif role == "deep":
        thinkers = [(i, b) for i, b in usable if "thinking" in i.capabilities] or usable
        return max(thinkers, key=lambda p: _rank_key(p[0], p[1], hardware))[0], \
            "the largest installed reasoning model that fits"
    else:
        why = "the best installed general model that fits"
    return max(usable, key=lambda p: _rank_key(p[0], p[1], hardware))[0], why


def route(task_kind, prompt, settings, hardware, installed_models, *, loaded=(), needs_tools=False, tools=(),
          private_context=False):
    """The Selection for this task. Pure and fail-closed: any problem keeps the request local (or returns no model)."""
    settings = settings if isinstance(settings, dict) else {}
    role = resolve_role(task_kind, prompt)
    try:
        return _route(role, prompt, settings, hardware, installed_models, loaded, needs_tools, tools, private_context)
    except Exception as error:  # noqa: BLE001 - never turn a routing problem into a cloud request
        return Selection(role, None, "none", reason=f"Routing failed ({type(error).__name__}); nothing was chosen.",
                         warnings=("routing error",))


def _route(role, prompt, settings, hardware, installed_models, loaded, needs_tools, tools, private_context):
    from .. import model_choice, model_trust

    infos = []
    for item in installed_models or ():
        try:
            infos.append(coerce_model(item))
        except ValueError:
            continue
    by_tag = {info.tag: info for info in infos}
    warnings = []
    vram = memory_budget(hardware)[0]
    kv = settings.get(KV_TYPE_SETTING)
    kv = kv if kv in KV_BYTES else "f16"

    external, external_why = (None, "")
    if role == "coder":
        external, external_why = external_gate(prompt, settings, tools=tools, private_context=private_context)
    if external and role == "coder":
        # Explicitly selected, consented and clean of private hints: the owner's choice of agent handles the code task.
        return Selection(role, None, external, reason=external_why, local=False, kv_cache_type=kv)

    if role == "verifier":
        pick, _ = _choose("fast", _eligible(infos, needs_tools=False), settings, hardware)
        reason = "Check deterministically first (format, JSON, syntax, exact answers); ask a model only when undecided."
        if pick is None:
            return Selection(role, None, "deterministic", reason=reason + " No local model is installed to fall back to.",
                             deterministic_first=True)
        return _selection(role, pick, settings, hardware, kv, loaded, vram, reason + f" The fallback model is {pick.tag}.",
                          needs_tools, engine="deterministic", warnings=warnings, deterministic_first=True)

    pinned = model_choice.local_choice_pinned(settings)
    pinned_tag = model_choice.everyday_model(settings) if pinned else None
    candidates = _eligible(infos, needs_tools=needs_tools)
    reason_prefix = ""
    chosen, why = None, ""

    if role == "deep" and settings.get("deep_brain") == "colibri":
        from .. import models

        try:
            ready = models.deep_brain_ready(settings)
        except Exception:  # noqa: BLE001
            ready = False
        if ready and not pinned:
            return Selection(role, None, "colibri", options={"think": True}, kv_cache_type=kv,
                             reason="You set up the Colibri deep brain on this PC, so deep tasks use it.")
    if pinned and pinned_tag in by_tag and role != "vision":
        chosen, why = by_tag[pinned_tag], "your pinned local model (it keeps every request on this PC)"
        if needs_tools and chosen not in _eligible([chosen], needs_tools=True, automatic=False):
            warnings.append("The pinned model is chat-only for tools.")
    if chosen is None:
        profile = {"fast": "voice", "chat": "balanced", "deep": "deep", "coder": "coding"}.get(role)
        tag = _profile_model(profile, settings) if profile else None
        if tag in by_tag and by_tag[tag] in _eligible([by_tag[tag]], needs_tools=needs_tools, automatic=False):
            chosen, why = by_tag[tag], f"your {profile} profile choice"
    if chosen is None and role == "chat":
        everyday = model_choice.everyday_model(settings)
        if everyday in by_tag and by_tag[everyday] in candidates:
            chosen, why = by_tag[everyday], "your everyday model"
    if chosen is None:
        chosen, why = _choose(role, candidates, settings, hardware)
    if role == "coder" and external is None and settings.get(EXTERNAL_SETTING):
        reason_prefix = external_why + " "
    if chosen is None:
        return Selection(role, None, "none", kv_cache_type=kv, reason=f"No model for the {role} role: {why}.",
                         warnings=tuple(warnings))
    return _selection(role, chosen, settings, hardware, kv, loaded, vram,
                      f"{reason_prefix}{role}: {chosen.tag}, {why}.", needs_tools, warnings=warnings)


def _selection(role, info, settings, hardware, kv, loaded, vram, reason, needs_tools, *, engine="ollama",
               warnings=(), deterministic_first=False):
    budget = _budget_for(info, hardware, settings)
    options = {}
    applied = []
    if budget.num_ctx:
        options["num_ctx"] = budget.num_ctx
        applied.append("num_ctx")
    if budget.num_gpu is not None:
        options["num_gpu"] = budget.num_gpu
    big = is_big(info, vram)
    options["keep_alive"] = KEEP_ALIVE_BIG if big else KEEP_ALIVE_SMALL
    applied.append("keep_alive")
    if role == "deep" and "thinking" in info.capabilities:
        options["think"] = True
        applied.append("think")
    warnings = list(warnings)
    if not budget.usable:
        warnings.append("This model does not fit this PC's memory; expect it to fail or be very slow.")
    plan = loading_plan(info, loaded, vram)
    trust = _trust(info)
    from .. import model_trust

    return Selection(role, info.tag, engine, options=options, applied=tuple(applied), kv_cache_type=kv,
                     quant_preference="q4_k_m" if big else (info.quant.lower() or "q4_k_m"),
                     reason=f"{reason} {budget.reason} {plan.reason}".strip(), local=True,
                     tools_allowed=trust in (model_trust.STANDARD, model_trust.TOOLS), unload=plan.unload,
                     deterministic_first=deterministic_first, warnings=tuple(warnings))


# -------------------------------------------------------------------------------------------------- verifier
def _python_ok(text):
    try:
        ast.parse(text)
        return True
    except SyntaxError:
        return False


def _check(output, check):
    kind = check.get("kind")
    if kind == "nonempty":
        return bool(str(output).strip())
    if kind == "equals":
        return str(output).strip() == str(check["value"]).strip()
    if kind == "contains":
        return str(check["value"]) in str(output)
    if kind == "regex":
        return re.search(check["value"], str(output), re.S) is not None
    if kind == "max_chars":
        return len(str(output)) <= int(check["value"])
    if kind == "json":
        try:
            json.loads(str(output))
            return True
        except ValueError:
            return False
    if kind == "json_keys":
        try:
            data = json.loads(str(output))
        except ValueError:
            return False
        return isinstance(data, dict) and all(key in data for key in check["value"])
    if kind == "python_syntax":
        return _python_ok(str(output))
    raise KeyError(kind)


def verify_output(output, checks, ask_model=None):
    """A cheap deterministic check first; `ask_model(question, output) -> bool` only for {"kind": "judge"} checks that
    no rule can decide, and only when every deterministic check already passed."""
    failed, judge = [], []
    for check in checks or ():
        if check.get("kind") == "judge":
            judge.append(check)
            continue
        try:
            if not _check(output, check):
                failed.append(check.get("kind", "?"))
        except (KeyError, TypeError, ValueError):
            failed.append(f"{check.get('kind', '?')} (bad check)")
    if failed:
        return Verification(False, "deterministic", tuple(failed), "A deterministic check failed: " + ", ".join(failed))
    if not judge:
        return Verification(True, "deterministic", (), "Every deterministic check passed.")
    if ask_model is None:
        return Verification(None, "undecided", (), "Deterministic checks passed; a model is needed for the rest.")
    for check in judge:
        if not ask_model(check.get("question", ""), output):
            return Verification(False, "model", ("judge",), "The model judged the output wrong.")
    return Verification(True, "model", (), "Deterministic checks passed and the model agreed.")
