"""Model providers (Jarvis 2.0 milestones 3.6 + 5.4): the local Ollama brain and the optional cloud brains.

One place for what used to be spread over runtime.py:
- the catalog: which models each provider offers, their labels, and the request settings each needs;
- the engines: Ollama on Jarvis's own listener (single owner: ollama_runtime.ensure_running), Groq, and Claude
  through the Anthropic Messages API (directly or through the user's local proxy);
- PROVIDERS: a small registry (local or cloud, which Credential Manager key it needs, whether it's usable now), so
  a new provider (an optional llama.cpp one, 5.3) is one entry here;
- the consent guard: a cloud engine is only built while the cloud brain is on, and for "every request" (personal
  data) only with the user's recorded consent (v2 2.11). runtime.build calls it before building a cloud engine.

runtime.py re-exports these names, so callers and tests that use runtime.make_engine etc. keep working.
"""
from contextvars import ContextVar
from dataclasses import dataclass
import json
import threading
from typing import Callable

from ollama_runtime import request_keep_alive

from . import cloud_compat, state, strict_local
from .strict_local import CloudNotAllowed
from .branding import ASSISTANT_NAME

ENDPOINT = "http://127.0.0.1:11436"


class NotReady(RuntimeError):
    """The local AI can't answer yet; the text is a whole sentence for the user (what is missing and where to add it)."""


NO_MODEL = (f"There is no AI on this PC yet, so {ASSISTANT_NAME} can only do quick commands, such as \"open Notepad\". Open AI Hub on the PC, "
            "pick one under Recommended for this PC, and press Download.")
MODELS = ("qwen3.5:9b", "qwen3.5:4b")

# ---------------------------------------------------------------- optional cloud brain (Groq) + privacy guard
GROQ_HOST = "https://api.groq.com"
# Models reached through the Anthropic Messages API (Anthropic directly, or the user's local proxy). Per-model request
# settings were verified against the proxy on 2026-11-22. proxy_only models are another vendor's model that the
# proxy serves under this id; they are offered only when a proxy endpoint is configured.
MESSAGES_MODELS = {
    "claude-haiku-5-5": {"label": "Claude Haiku 5.5", "vendor": "Anthropic",
                         "params": {"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}}},
    "claude-sonnet-5-5": {"label": "Claude Sonnet 5.5", "vendor": "Anthropic",
                          "params": {"thinking": {"type": "between_tools"}, "output_config": {"effort": "low"}}},
    # Opus 5.5 always thinks (thinking can't be turned off); effort is its only control.
    "claude-opus-5-5": {"label": "Claude Opus 5.5", "vendor": "Anthropic", "params": {"output_config": {"effort": "low"}}},
    "claude-fable-5-dd-los-2.6-tpg": {"label": "GPT Sol 6.2", "vendor": "OpenAI (via proxy)", "params": {},
                                      "proxy_only": True},
}
GROQ_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
CLOUD_MODELS = (*GROQ_MODELS, *MESSAGES_MODELS)
# provider -> (label, secret name). The OpenAI-compatible providers added by key (cloud_compat.py) are listed too.
CLOUD_PROVIDERS = {"groq": ("Groq", "groq"), "claude": ("Claude", "anthropic"),
                   **{provider.id: (provider.label, provider.secret) for provider in cloud_compat.COMPAT.values()}}


def messages_model_options(settings):
    has_proxy = bool(str(settings.get("claude_base_url") or "").strip())
    return [model for model, info in MESSAGES_MODELS.items() if has_proxy or not info.get("proxy_only")]


def cloud_choice(settings, spoken=False):
    """(provider, model) for the cloud brain from settings. Voice calls may use their own, faster Claude model."""
    provider = settings.get("cloud_provider") if settings.get("cloud_provider") in CLOUD_PROVIDERS else "groq"
    if provider == "claude":
        options = messages_model_options(settings)
        model = (spoken and settings.get("voice_claude_model")) or settings.get("claude_model")
        return provider, model if model in options else options[0]
    if provider in cloud_compat.COMPAT:
        return provider, cloud_compat.compat_model(provider, settings)
    model = settings.get("cloud_model") if settings.get("cloud_model") in GROQ_MODELS else GROQ_MODELS[0]
    return provider, model


def brain_label(provider, model):
    if provider == "claude":
        info = MESSAGES_MODELS.get(model, {})
        return info.get("label", model), info.get("vendor", "Anthropic")
    if provider in cloud_compat.COMPAT:
        return model, cloud_compat.COMPAT[provider].label
    return model.replace("openai/", "").upper(), "Groq"


PROFILES = {"eco": {"num_ctx": 4096, "max_tokens": 768}, "balanced": {"num_ctx": 4096, "max_tokens": 1024},
            "performance": {"num_ctx": 8192, "max_tokens": 2048}}


def claude_base_url(settings):
    """A custom Claude endpoint: only localhost (a proxy on this PC) or an https URL; empty = Anthropic directly."""
    from urllib.parse import urlsplit

    url = str(settings.get("claude_base_url") or "").strip().rstrip("/")
    if not url:
        return ""
    parts = urlsplit(url)
    local = parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1")
    if not (local or parts.scheme == "https") or parts.username or parts.password:
        raise RuntimeError("The Claude endpoint must be a localhost proxy or an https URL")
    return url


def make_claude_engine(model):
    """Claude (Anthropic Messages API, official SDK) behind the same generate() contract OpenJarvis agents use."""
    strict_local.guard("cloud_brain", "claude")  # also with a localhost proxy: it forwards to the cloud
    import anthropic

    from .secret_store import get_secret

    key = get_secret("anthropic")
    if not key:
        raise RuntimeError("No Claude API key is stored. Add it on the PC in Settings, General, Your keys.")
    base_url = claude_base_url(state.load_settings())

    class ClaudeEngine:
        engine_id = "claude"

        def __init__(self):
            # Explicit settings so stray ANTHROPIC_* environment variables can't redirect Jarvis.
            if base_url:  # a local Anthropic-compatible proxy: token sent as a bearer token (ANTHROPIC_AUTH_TOKEN)
                self._client = anthropic.Anthropic(auth_token=key, api_key=None, base_url=base_url, timeout=60.0,
                                                   max_retries=1)
            else:
                self._client = anthropic.Anthropic(api_key=key, base_url="https://api.anthropic.com", timeout=60.0,
                                                   max_retries=1)
            self._raw = {}  # tool_use id -> the assistant's full content blocks, replayed unchanged next turn

        def _convert(self, messages):
            system, out = [], []
            for message in messages:
                role = getattr(message.role, "value", str(message.role))
                if role == "system":
                    system.append(message.content or "")
                elif role == "tool":
                    block = {"type": "tool_result", "tool_use_id": message.tool_call_id,
                             "content": message.content or "(no output)"}
                    previous = out[-1] if out else None
                    if previous and previous["role"] == "user" and isinstance(previous["content"], list) \
                            and previous["content"] and previous["content"][0].get("type") == "tool_result":
                        previous["content"].append(block)  # all results of one turn go back in one message
                    else:
                        out.append({"role": "user", "content": [block]})
                elif role == "assistant" and message.tool_calls:
                    raw = self._raw.get(message.tool_calls[0].id)
                    if raw is None:
                        raw = ([{"type": "text", "text": message.content}] if message.content else []) + [
                            {"type": "tool_use", "id": call.id, "name": call.name,
                             "input": json.loads(call.arguments or "{}")} for call in message.tool_calls]
                    out.append({"role": "assistant", "content": raw})
                else:
                    out.append({"role": "assistant" if role == "assistant" else "user",
                                "content": message.content or ""})
            return "\n\n".join(part for part in system if part), out

        def _create(self, params):
            """messages.create, or streamed when this request asked for the reply as it is written (launch brief B5:
            the request token's `on_text` sink, as for the local engine). Text after a tool_use block starts is not
            shown: that reply is a tool call, and the next model call starts a new reply."""
            sink = getattr(state.current_request(), "on_text", None)
            if sink is None:
                return self._client.messages.create(**params)
            sink("reset")
            shown = tool = False
            with self._client.messages.stream(**params) as stream:
                for event in stream:
                    if event.type == "content_block_start" and event.content_block.type == "tool_use":
                        if shown and not tool:
                            sink("reset")
                        tool = True
                    elif (event.type == "content_block_delta" and event.delta.type == "text_delta"
                          and not tool and event.delta.text):
                        sink("text", event.delta.text)
                        shown = True
                return stream.get_final_message()

        def generate(self, messages, *, model, max_tokens=2048, tools=None, **_ignored):
            strict_local.guard("cloud_brain", "claude")
            if state.paused():
                raise RuntimeError(f"{ASSISTANT_NAME} is paused.")
            if model not in MESSAGES_MODELS or (MESSAGES_MODELS[model].get("proxy_only") and not base_url):
                raise RuntimeError("Cloud model is outside the allowlist.")
            system, converted = self._convert(messages)
            # Fast replies: thinking off (Haiku: disabled; Sonnet 5.5: between_tools) and low effort where supported.
            params = {"model": model, "max_tokens": max(max_tokens, 4096), "messages": converted,
                      **MESSAGES_MODELS[model]["params"]}
            if system:
                params["system"] = system
            if tools:
                params["tools"] = [{"name": tool["function"]["name"],
                                    "description": tool["function"].get("description", ""),
                                    "input_schema": tool["function"].get("parameters")
                                    or {"type": "object", "properties": {}}} for tool in tools]
            note = " Switch the brain to Local or try again. Nothing was sent to the local model instead."
            try:
                response = self._create(params)
            except anthropic.AuthenticationError as error:
                raise RuntimeError("The Claude API key was rejected. Add a valid key on the PC in "
                                   "Settings, General, Your keys." + note) from error
            except anthropic.RateLimitError as error:
                raise RuntimeError("The Claude API rate limit was reached; wait a minute." + note) from error
            except anthropic.APIStatusError as error:
                raise RuntimeError(f"The Claude API returned an error ({error.status_code})." + note) from error
            except anthropic.APIConnectionError as error:
                raise RuntimeError("The Claude API could not be reached." + note) from error
            usage = {"prompt_tokens": response.usage.input_tokens, "completion_tokens": response.usage.output_tokens,
                     "total_tokens": response.usage.input_tokens + response.usage.output_tokens}
            if response.stop_reason == "refusal":
                return {"content": "Claude declined this request.", "usage": usage, "model": response.model,
                        "finish_reason": "refusal"}
            text = "".join(block.text for block in response.content if block.type == "text")
            calls = [block for block in response.content if block.type == "tool_use"]
            result = {"content": text, "usage": usage, "model": response.model, "finish_reason": response.stop_reason}
            if calls:
                raw = [block.model_dump(exclude_none=True) for block in response.content]
                for call in calls:
                    self._raw[call.id] = raw
                result["tool_calls"] = [{"id": call.id, "name": call.name, "arguments": json.dumps(call.input)}
                                        for call in calls]
            return result

    return ClaudeEngine()


def make_cloud_engine(model, provider=None):
    """The engine for a cloud model. `provider` names an OpenAI-compatible provider added by key (cloud_compat.py): their
    model ids can overlap, so the chosen provider (never the model id alone) decides where a request goes."""
    strict_local.guard("cloud_brain", provider or "")
    if provider in cloud_compat.COMPAT:
        return cloud_compat.make_compat_engine(provider, model)
    if model in MESSAGES_MODELS:
        return make_claude_engine(model)
    if model not in GROQ_MODELS:
        owner = provider_of(model, state.load_settings())
        if owner is not None and owner.id in cloud_compat.COMPAT:
            return cloud_compat.make_compat_engine(owner.id, model)
    from openjarvis.engine._openai_compat import _OpenAICompatibleEngine

    from .secret_store import get_secret

    class GroqEngine(_OpenAICompatibleEngine):
        engine_id = "groq"
        _default_host = GROQ_HOST
        _api_prefix = "/openai/v1"

        def _resolve_model_id(self, name):
            return name

        def generate(self, messages, *, model, **kwargs):
            strict_local.guard("cloud_brain", "groq")
            if state.paused():
                raise RuntimeError(f"{ASSISTANT_NAME} is paused.")
            if model not in GROQ_MODELS:
                raise RuntimeError("Cloud model is outside the allowlist.")
            kwargs.pop("think", None)
            kwargs.pop("num_ctx", None)
            kwargs.setdefault("reasoning_effort", "low")
            try:
                return super().generate(messages, model=model, **kwargs)
            except Exception as error:  # noqa: BLE001 - report clearly; never fall back silently
                text = str(error)
                if "429" in text:
                    raise RuntimeError("The Groq cloud brain hit its free-tier rate limit. Wait a minute, or switch "
                                       "the brain to Local. Nothing was sent to the local model instead.") from error
                raise RuntimeError(f"The Groq cloud brain is unavailable ({text[:160]}). Switch the brain to Local "
                                   "or try again. Nothing was sent to the local model instead.") from error

    key = get_secret("groq")
    if not key:
        raise RuntimeError("No Groq API key is stored. Add it on the PC in Settings, General, Your keys.")
    return GroqEngine(host=GROQ_HOST, api_key=key, timeout=60)


def streamed_chat(client, payload, sink, token=None):
    """POST /api/chat with streaming, passing the reply's text to `sink` as it arrives, and return a Response shaped
    like Ollama's non-streamed one (so OpenJarvis parses it exactly as before).

    sink("reset") starts each model call (an automatic retry or the step after a tool starts a new reply) and comes
    again if the call turns out to be a tool call; sink("text", piece) is the visible text. Thinking text is never
    passed on. A cancelled `token` ends the read early; the agent then sees the request was stopped.
    """
    import httpx

    sink("reset")
    content, calls, last = [], [], {}
    with client.stream("POST", "/api/chat", json={**payload, "stream": True}) as response:
        if response.status_code >= 400:
            response.read()
            return response   # OllamaEngine raises for it exactly as for a non-streamed error
        for line in response.iter_lines():
            if not line.strip():
                continue
            chunk = json.loads(line)
            if chunk.get("error"):
                # The same message OllamaEngine gives a failed non-streamed call (LocalEngine's tool-call fallback
                # looks for "returned 500").
                raise RuntimeError(f"Ollama returned 500: {str(chunk['error'])[:500]}")
            message = chunk.get("message") or {}
            if message.get("tool_calls"):
                if not calls and content:
                    sink("reset")   # the text so far was a preamble to a tool call, not the answer
                calls.extend(message["tool_calls"])
            piece = message.get("content") or ""
            if piece:
                content.append(piece)
                if not calls:
                    sink("text", piece)
            if chunk.get("done"):
                last = chunk
                break
            if token is not None and token.cancelled:
                break
    final = {**last, "done": True,
             "message": {"role": "assistant", "content": "".join(content), **({"tool_calls": calls} if calls else {})}}
    return httpx.Response(200, json=final, request=response.request)


def local_weight_names(items):
    return {item["name"] for item in items
            if isinstance(item, dict) and isinstance(item.get("name"), str)
            and isinstance(item.get("size"), (int, float)) and item["size"] > 0
            and not item.get("remote_model") and not item.get("remote_host")}


_turn_fallback = ContextVar("ollama_turn_fallback", default=None)


def local_model_allowed(model):
    """The two approved Fast models, the official catalog, the community catalog and the user's own imports. Whether a
    non-official model may use tools is decided separately (model_trust)."""
    if model in MODELS:
        return True
    from . import brain_profiles

    return brain_profiles.local_model_allowed(model)


def _ollama_model_for_turn(chosen, installed):
    from . import brain_fit, gpu

    if chosen not in MODELS:
        return chosen  # a profile's own model: no automatic swap to a smaller one

    request = state.current_request()
    previous = _turn_fallback.get()
    if previous is not None and previous[0] is not request:
        _turn_fallback.set(None)
        previous = None

    loaded = gpu.loaded_models()
    if loaded is None or chosen in loaded:
        return chosen
    adapt = state.load_settings().get("adapt_to_gpu", True)
    if (adapt and previous is not None and previous[1] == chosen
            and previous[2] in installed and previous[2] in loaded):
        return previous[2]

    gpu.make_room(gpu.LLM_MB.get(chosen, 6000))
    if not adapt:
        return chosen
    fit = brain_fit.decide_fit(chosen, gpu.free_mb(), installed=installed, loaded=loaded)
    if fit.model is None or fit.model == chosen:
        return chosen
    if request is not None:
        _turn_fallback.set((request, chosen, fit.model))
    state.audit("engine", "gpu_fallback", {"requested": chosen, "model": fit.model, "reason": fit.reason})
    return fit.model


# One local engine per performance profile, reused by every turn (2026-11-30: building it per turn cost ~0.42 s - two
# HTTP clients each loading the system certificate store, for a plain http://127.0.0.1 connection - on every model
# turn, typed or spoken). The engine keeps no per-turn state; httpx clients are thread-safe.
_engines = {}
_engines_lock = threading.Lock()


def release_engine(engine):
    """Close a per-turn engine's connection after use. The shared local engine stays open: closing it after a turn
    broke every later local turn (2026-11-30)."""
    if getattr(engine, "jarvis_shared", False) is not True:
        engine._client.close()


def make_engine(model, profile="balanced", *, num_ctx=None, think=None, keep_alive=None):
    """The shared local engine for a Performance profile. A brain profile's own context size, thinking or keep-alive
    gets its own shared engine too (the values are validated to a few choices, so there are only a handful); every one
    is shared and never closed after a turn."""
    plain = num_ctx is None and not think and not keep_alive
    key = profile if plain else (profile, num_ctx, bool(think), keep_alive)
    if any(part == "cloud" or part.endswith("-cloud") for part in str(model).split(":")):
        strict_local.guard("ollama_cloud_model", "ollama")  # an Ollama ":cloud" tag runs on Ollama's servers
    with _engines_lock:
        engine = _engines.get(key)
        if engine is None:
            engine = _engines[key] = (_local_engine(profile) if plain else
                                      _local_engine(profile, num_ctx=num_ctx, think=think, keep_alive=keep_alive))
            engine.jarvis_shared = True  # never closed after a turn (assistant.release_engine)
    return engine


def _local_engine(profile, num_ctx=None, think=None, keep_alive=None):
    import httpx
    from openjarvis.engine.ollama import OllamaEngine

    settings = dict(PROFILES[profile])
    if num_ctx is not None:
        settings["num_ctx"] = num_ctx

    class StreamingClient(httpx.Client):
        """Streams the reply when this request asked for it (Jarvis Desktop's chat, launch brief B5): the request
        token carries an `on_text` sink. Everything else (voice, the phone, JSON-mode turns) is posted as before."""

        def post(self, url, *args, **kwargs):
            request = state.current_request()
            sink = getattr(request, "on_text", None)
            payload = kwargs.get("json")
            if url == "/api/chat" and isinstance(payload, dict) and payload.get("keep_alive") is None:
                payload = {**payload, "keep_alive": keep_alive or request_keep_alive()}
                kwargs["json"] = payload
            if (sink is not None and url == "/api/chat" and isinstance(payload, dict) and not args
                    and payload.get("stream") is False and "format" not in payload):
                return streamed_chat(self, payload, sink, request)
            return super().post(url, *args, **kwargs)

    class LocalEngine(OllamaEngine):
        """Ollama pinned to the dedicated localhost listener and approved local models."""

        def __init__(self):
            super().__init__(host=ENDPOINT, timeout=300)
            self._client.close()
            self._client = StreamingClient(base_url=ENDPOINT, timeout=httpx.Timeout(300, connect=3), trust_env=False)

        def generate(self, messages, *, model, **kwargs):
            if state.paused():
                raise RuntimeError(f"{ASSISTANT_NAME} is paused.")
            if not local_model_allowed(model):
                raise RuntimeError("Model is outside the local allowlist.")
            try:
                response = self._client.get("/api/tags")
            except httpx.ConnectError as error:
                import ollama_runtime

                from .tools_misc import ENGINE_DOWN, ENGINE_MISSING

                raise NotReady(ENGINE_DOWN if ollama_runtime.installed() else ENGINE_MISSING) from error
            response.raise_for_status()
            installed = local_weight_names(response.json()["models"])
            if model not in installed:
                raise NotReady(f"The AI \"{model}\" isn't on this PC. Choose another one, or download it, in AI Hub on the PC." if installed
                               else NO_MODEL)
            kwargs["num_ctx"] = settings["num_ctx"]
            kwargs["think"] = bool(think)
            if kwargs.get("tools"):
                # Both the native template and the JSON fallback render the schemas as prompt text.
                # Canonicalize a copy, including property maps supplied by approved MCP tools.
                ordered = sorted(kwargs["tools"], key=lambda tool: tool["function"]["name"])
                kwargs["tools"] = json.loads(json.dumps(ordered, sort_keys=True))
            requested = model
            model = _ollama_model_for_turn(requested, installed)
            from openjarvis.engine.ollama import EngineConnectionError

            connection_retried = False
            while True:
                try:
                    result = super().generate(messages, model=model, **kwargs)
                    break
                except EngineConnectionError:
                    # A cold model load can exceed the first request; retry once after the load.
                    if connection_retried or state.paused():
                        raise
                    connection_retried = True
                    state.audit("engine", "retry", {"reason": "connection or load timeout"})
                except RuntimeError as error:
                    # Ollama's built-in qwen3.5 tool-call parser rejects some outputs
                    # (measured: when two tools fit the request equally, it fails
                    # deterministically even at temperature 0). Fall back to a JSON
                    # tool-call protocol that this engine parses itself.
                    if "returned 500" not in str(error) or not kwargs.get("tools") or state.paused():
                        raise
                    state.audit("engine", "json_fallback", {"reason": str(error)[:200]})
                    result = self._json_tool_turn(messages, model, kwargs)
                    break
            if model != requested:
                result["model"] = model
            return result

        def _json_tool_turn(self, messages, model, kwargs):
            from openjarvis.core.types import Message, Role

            tools = kwargs.pop("tools")
            names = {tool["function"]["name"] for tool in tools}
            catalog = "\n".join(
                f"- {tool['function']['name']}: {tool['function']['description']} "
                f"args={json.dumps(tool['function']['parameters'].get('properties', {}), separators=(',', ':'))}"
                for tool in tools)
            instruction = Message(role=Role.SYSTEM, content=(
                "Reply with one JSON object only. To use a tool: "
                '{"tool": "<name>", "arguments": {...}}. To answer the user: {"answer": "<text>"}. '
                f"Use one tool per reply. Tools:\n{catalog}"))
            kwargs["response_format"] = {"type": "json_object"}
            kwargs["temperature"] = 0.0
            result = super().generate([*messages, instruction], model=model, **kwargs)
            try:
                data = json.loads(result.get("content") or "{}")
            except json.JSONDecodeError:
                return result
            if isinstance(data, dict) and data.get("tool") in names and isinstance(data.get("arguments", {}), dict):
                result["content"] = ""
                result["tool_calls"] = [{"id": "json_fallback_0", "name": data["tool"],
                                         "arguments": json.dumps(data.get("arguments", {}))}]
            elif isinstance(data, dict) and isinstance(data.get("answer"), str):
                result["content"] = data["answer"]
            return result

    return LocalEngine()


# ---------------------------------------------------------------- the provider registry and the consent guard

@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    kind: str                                   # "local" or "cloud"
    secret: str | None                          # Credential Manager name of its key, if it needs one
    models: Callable[[dict], list]              # the models it offers, given the settings

    def has_key(self):
        if not self.secret:
            return True
        from .secret_store import has_secret

        return has_secret(self.secret)


PROVIDERS = {
    "ollama": Provider("ollama", "Ollama (this PC)", "local", None, lambda settings: list(MODELS)),
    "llamacpp": Provider("llamacpp", "llama.cpp (this PC)", "local", None,
                         lambda settings: [settings["llamacpp_model"]] if settings.get("llamacpp_model") else []),
    "colibri": Provider("colibri", "Colibri deep brain (this PC)", "local", None,
                        lambda settings: [settings["colibri_model"]] if settings.get("colibri_model") else []),
    "groq": Provider("groq", "Groq", "cloud", "groq", lambda settings: list(GROQ_MODELS)),
    "claude": Provider("claude", "Claude", "cloud", "anthropic", messages_model_options),
    **{compat.id: Provider(compat.id, compat.label, "cloud", compat.secret,
                           (lambda settings, _id=compat.id: cloud_compat.model_options(_id, settings)))
       for compat in cloud_compat.COMPAT.values()},
}


def provider_of(model, settings=None):
    """The provider that serves this model id (None when no provider offers it)."""
    if settings and model and model == settings.get("llamacpp_model"):
        return PROVIDERS["llamacpp"]
    if settings and model and model == settings.get("colibri_model"):
        return PROVIDERS["colibri"]
    if model in MODELS:
        return PROVIDERS["ollama"]
    if model in GROQ_MODELS:
        return PROVIDERS["groq"]
    if model in MESSAGES_MODELS:
        return PROVIDERS["claude"]
    if model:
        for compat in cloud_compat.COMPAT.values():
            if compat.custom:
                cfg = cloud_compat.custom_config(settings) if settings else None
                if cfg and model == cfg["model"]:
                    return PROVIDERS[compat.id]
            elif model in compat.models:
                return PROVIDERS[compat.id]
    return None


def label_of(model, settings=None):
    """(label, vendor) for any model id."""
    provider = provider_of(model, settings)
    if provider is not None and provider.id == "llamacpp":
        return model, "llama.cpp"
    if provider is not None and provider.id == "colibri":
        return model, "Colibri"
    if provider is None or provider.id == "ollama":
        return model, "Ollama"
    return brain_label(provider.id, model)


def catalog(settings):
    """Every provider, whether it can be used now, and its models with labels (for the settings screens)."""
    out = []
    for provider in PROVIDERS.values():
        if provider.id == "llamacpp":
            try:
                ready = bool(llamacpp_url(settings) and settings.get("llamacpp_model"))
            except RuntimeError:
                ready = False
        elif provider.id == "colibri":
            ready = deep_brain_ready(settings)
        elif provider.id in cloud_compat.COMPAT:
            ready = provider.has_key() and cloud_compat.is_ready(provider.id, settings)
        else:
            ready = provider.has_key() if provider.kind == "cloud" else True
        if provider.id == "colibri":
            active = ready
        else:
            active = provider.id == local_provider(settings) if provider.kind == "local" else None
        compat = cloud_compat.COMPAT.get(provider.id)
        out.append({"id": provider.id, "label": provider.label, "kind": provider.kind, "ready": ready,
                    "active": active,
                    "note": compat.note if compat else "",
                    "chat_only": bool(compat) and not cloud_compat.tools_allowed(provider.id, settings),
                    "models": [{"id": model, "label": label_of(model, settings)[0]}
                               for model in provider.models(settings)]})
    return out


def ensure_cloud_allowed(settings, everything):
    """Raise unless a cloud engine may be built now: strict local-only mode is off, the cloud brain is on and, when it
    will see every request (personal data), the user's consent is on record. Nothing falls back to anything silently."""
    strict_local.guard("cloud_brain", cloud_choice(settings)[0], settings)
    if not settings.get("cloud_brain"):
        raise CloudNotAllowed("The cloud brain is off; this request stays on the local brain.")
    consent = settings.get("cloud_consent") or {}
    if everything and not consent.get("since"):
        raise CloudNotAllowed("Sending every request to the cloud needs your consent first (Settings > Brain).")
    if everything and not consent_matches(settings):
        raise CloudNotAllowed("Your consent to send everything was for another provider; confirm it again for this "
                              "one (Settings > Brain).")


def consent_covers(given, provider):
    """A consent to "every request" recorded for `given` covers `provider`: the same one, or one from before the provider
    was recorded. Groq and Claude, the two the owner already used, keep sharing one consent; any provider added by key
    needs its own, so switching to it (or from it) never extends the consent silently."""
    builtin = ("groq", "claude")
    return not given or given == provider or (given in builtin and provider in builtin)


def consent_matches(settings):
    return consent_covers((settings.get("cloud_consent") or {}).get("provider"), cloud_choice(settings)[0])


def engine_for(model, profile="balanced", settings=None):
    """The engine for a model id, whichever provider serves it."""
    provider = provider_of(model, settings)
    if provider is None:
        raise RuntimeError(f"No provider offers the model {model!r}.")
    if provider.id == "llamacpp":
        return make_llamacpp_engine(settings, profile)
    if provider.id == "colibri":
        return make_colibri_engine(settings)
    return make_engine(model, profile) if provider.id == "ollama" else make_cloud_engine(model)


# ---------------------------------------------------------------- optional llama.cpp provider (v2 5.3)
# A llama.cpp server the user runs on this PC (`llama-server --jinja -m <model.gguf> --port 8080`), used as the local
# brain instead of Ollama when they choose it (`iris-settings local-brain llamacpp --url ... --model ...`). It is a
# local brain: nothing leaves the PC, so the privacy guard treats it like Ollama. Off unless chosen.

def llamacpp_url(settings):
    """The llama.cpp server's address: only http on this PC (127.0.0.1, localhost, ::1); empty = not set up."""
    from urllib.parse import urlsplit

    url = str(settings.get("llamacpp_url") or "").strip().rstrip("/")
    if not url:
        return ""
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "localhost", "::1") or parts.username \
            or parts.password or parts.path or parts.query:
        raise RuntimeError("llama.cpp must run on this PC: use an address like http://127.0.0.1:8080")
    return url


def local_provider(settings):
    """"llamacpp" when the user chose it and it is set up, else "ollama" (the default)."""
    try:
        ready = bool(llamacpp_url(settings) and settings.get("llamacpp_model"))
    except RuntimeError:
        ready = False
    return "llamacpp" if settings.get("local_provider") == "llamacpp" and ready else "ollama"


def llamacpp_models(url):
    """The model ids a llama.cpp server says it serves (raises when it doesn't answer)."""
    import httpx

    with httpx.Client(base_url=llamacpp_url({"llamacpp_url": url}), timeout=httpx.Timeout(10, connect=3),
                      trust_env=False) as client:
        response = client.get("/v1/models")
        response.raise_for_status()
        return [item.get("id") for item in response.json().get("data", []) if item.get("id")]


def make_llamacpp_engine(settings, profile="balanced"):
    """llama.cpp's OpenAI-compatible server, pinned to this PC and to the one model the user chose."""
    import httpx
    from openjarvis.engine._openai_compat import _OpenAICompatibleEngine

    url = llamacpp_url(settings)
    allowed = str(settings.get("llamacpp_model") or "")
    if not url or not allowed:
        raise RuntimeError("llama.cpp isn't set up. Run: iris-settings local-brain llamacpp --url ... --model ...")
    limit = PROFILES.get(profile, PROFILES["balanced"])["max_tokens"]

    class LlamaCppEngine(_OpenAICompatibleEngine):
        engine_id = "llamacpp"
        _default_host = url
        _api_prefix = "/v1"

        def __init__(self):
            super().__init__(host=url, timeout=300)
            self._client.close()  # never through a proxy: it is on this PC
            self._client = httpx.Client(base_url=url, timeout=httpx.Timeout(300, connect=3), trust_env=False)

        def _resolve_model_id(self, name):
            return name

        def generate(self, messages, *, model, **kwargs):
            if state.paused():
                raise RuntimeError(f"{ASSISTANT_NAME} is paused.")
            if model != allowed:
                raise RuntimeError("Model is outside the local allowlist.")
            kwargs.pop("think", None)
            kwargs.pop("num_ctx", None)
            kwargs["max_tokens"] = min(int(kwargs.get("max_tokens") or limit), limit)
            try:
                return super().generate(messages, model=model, **kwargs)
            except Exception as error:  # noqa: BLE001 - say what to do; never fall back silently
                raise RuntimeError(f"The llama.cpp server at {url} isn't answering ({str(error)[:160]}). Start it, or "
                                   "switch back: iris-settings local-brain ollama. Nothing was sent anywhere "
                                   "else.") from error

    return LlamaCppEngine()


# ---------------------------------------------------------------- optional Colibri deep brain (launch brief B1)
# Colibri (github.com/JustVugg/colibri, Apache-2.0) runs large Mixture-of-Experts models from RAM and disk, with the
# GPU optional. Jarvis talks to its OpenAI-compatible server (`coli serve`) on this PC only, with an API key Jarvis
# keeps in Credential Manager, one pinned model, and max_tokens on every request (upstream #2900: qwen36 on 8 GB cards
# stalls without it). It is the deep brain, not the local brain: off unless chosen, and when it fails the request fails
# with that reason; it never falls back to another brain by itself.
COLIBRI_SECRET = "colibri"
COLIBRI_MAX_TOKENS = 2048
COLIBRI_TIMEOUT = 600  # seconds: Colibri's first token can take minutes on long prompts (expert streaming)


def colibri_url(settings):
    """The Colibri server's address: only http on this PC (127.0.0.1, localhost, ::1); empty = not set up."""
    from urllib.parse import urlsplit

    url = str(settings.get("colibri_url") or "").strip().rstrip("/")
    if not url:
        return ""
    parts = urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "localhost", "::1") or parts.username \
            or parts.password or parts.path or parts.query:
        raise RuntimeError("Colibri must run on this PC: use an address like http://127.0.0.1:11437")
    return url


def deep_brain_ready(settings):
    """The deep brain is chosen and set up (an address on this PC and a model)."""
    try:
        return settings.get("deep_brain") == "colibri" and bool(colibri_url(settings) and settings.get("colibri_model"))
    except RuntimeError:
        return False


def colibri_key(create=False):
    """The API key Jarvis starts Colibri with and sends to it (Credential Manager). create: make one if missing."""
    import secrets

    from .secret_store import get_secret, set_secret

    key = get_secret(COLIBRI_SECRET)
    if not key and create:
        key = secrets.token_urlsafe(32)
        set_secret(COLIBRI_SECRET, key)
    return key


def colibri_models(settings, key=None):
    """The model ids the Colibri server says it serves (raises when it doesn't answer)."""
    import httpx

    url = colibri_url(settings)
    key = key if key is not None else colibri_key()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    with httpx.Client(base_url=url, timeout=httpx.Timeout(10, connect=3), trust_env=False, headers=headers) as client:
        response = client.get("/v1/models")
        response.raise_for_status()
        return [item.get("id") for item in response.json().get("data", []) if item.get("id")]


def make_colibri_engine(settings, max_tokens=None):
    """Colibri's OpenAI-compatible server, pinned to this PC, to the one model chosen, and to Jarvis's key."""
    import httpx
    from openjarvis.engine._openai_compat import _OpenAICompatibleEngine

    if not deep_brain_ready(settings):
        raise RuntimeError("The Colibri deep brain isn't set up. Run: iris-settings deep-brain colibri --model ...")
    url = colibri_url(settings)
    allowed = str(settings["colibri_model"])
    key = colibri_key()
    if not key:
        raise RuntimeError("The Colibri deep brain has no key yet. Run: iris-settings deep-brain colibri --model ...")
    limit = int(max_tokens or COLIBRI_MAX_TOKENS)

    class ColibriEngine(_OpenAICompatibleEngine):
        engine_id = "colibri"
        _default_host = url
        _api_prefix = "/v1"

        def __init__(self):
            super().__init__(host=url, timeout=COLIBRI_TIMEOUT)
            self._client.close()  # never through a proxy: it is on this PC
            self._client = httpx.Client(base_url=url, timeout=httpx.Timeout(COLIBRI_TIMEOUT, connect=3),
                                        trust_env=False, headers={"Authorization": f"Bearer {key}"})

        def _resolve_model_id(self, name):
            return name

        def generate(self, messages, *, model, **kwargs):
            if state.paused():
                raise RuntimeError(f"{ASSISTANT_NAME} is paused.")
            if model != allowed:
                raise RuntimeError("Model is outside the deep brain's allowlist.")
            kwargs.pop("think", None)
            kwargs.pop("num_ctx", None)
            kwargs["max_tokens"] = min(int(kwargs.get("max_tokens") or limit), limit)  # always set (upstream #2900)
            try:
                return super().generate(messages, model=model, **kwargs)
            except Exception as error:  # noqa: BLE001 - say what happened; never fall back silently
                raise RuntimeError(f"The Colibri deep brain at {url} didn't answer ({str(error)[:160]}). Nothing was "
                                   "sent anywhere else.") from error

    return ColibriEngine()
