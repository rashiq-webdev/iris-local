"""More cloud brains, added by API key (owner, 2026-12-03: "add all AI providers through key").

Every provider here speaks the OpenAI chat-completions API and is wired exactly like Groq (models.py): a key in Windows
Credential Manager under the provider's own name -> PROVIDERS -> make_cloud_engine -> ensure_cloud_allowed (the cloud
brain must be on, and "every request" needs the user's consent) -> runtime.build's privacy guard (CLOUD_SAFE_TOOLS,
PRIVATE_HINTS). Storing a key never turns a cloud brain on, and nothing falls back to anything silently.

Fixed providers have hard-coded https base URLs. The "Custom OpenAI-compatible endpoint" takes a URL from the user, so
it is checked twice: when it is saved (https only, no credentials, no IP-literal or private-looking host, no query), and
on every request (the host is resolved and every answer must be a public address; the request is then pinned to that
address so the DNS answer can't change between the check and the connection). Redirects are never followed and a
response is size-capped.
"""
from dataclasses import dataclass
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import httpx

from . import state, strict_local
from .branding import ASSISTANT_NAME

MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}$")
# OpenRouter ids are "vendor/model" with an optional ":variant" (":free"), so any such id is accepted there.
OPENROUTER_MODEL = re.compile(r"^[A-Za-z0-9._-]{1,64}/[A-Za-z0-9._+-]{1,96}(?::[A-Za-z0-9._-]{1,32})?$")
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
TIMEOUT = httpx.Timeout(60.0, connect=10.0)


@dataclass(frozen=True)
class CompatProvider:
    id: str
    label: str
    secret: str                  # Credential Manager name of its key
    base_url: str                # fixed, https; "" for the custom endpoint (the user's, validated)
    models: tuple = ()           # well-known model ids
    tools: bool = True           # False = chat-only: no tools are ever offered to it
    note: str = ""               # plain-words pricing note, only where the provider's docs say so
    any_model: bool = False      # OpenRouter: any "vendor/model[:variant]" id
    custom: bool = False


# Base URLs and model ids were read from each provider's public docs on 2026-12-03 (see the notes in the task report).
COMPAT = {p.id: p for p in (
    CompatProvider("openrouter", "OpenRouter", "openrouter", "https://openrouter.ai/api/v1",
                   ("openrouter/free", "openai/gpt-5.2"),
                   note="Models ending in :free cost nothing (with tighter limits); the others are billed per use.",
                   any_model=True),
    CompatProvider("cerebras", "Cerebras", "cerebras", "https://api.cerebras.ai/v1", ("gpt-oss-120b", "qwen-3.8-27b"),
                   note="A free trial tier is available; pay as you go after that."),
    CompatProvider("mistral", "Mistral", "mistral", "https://api.mistral.ai/v1",
                   ("mistral-large-latest", "mistral-medium-latest", "mistral-small-latest")),
    CompatProvider("together", "Together AI", "together", "https://api.together.ai/v1",
                   ("deepseek-ai/DeepSeek-V4.1-Flash", "MiniMaxAI/MiniMax-M3.1-Flash", "Qwen/Qwen3.5-9B",
                    "zai-org/GLM-5.2")),
    CompatProvider("deepseek", "DeepSeek", "deepseek", "https://api.deepseek.com", ("deepseek-flash", "deepseek-v4-pro"),
                   note="Pay as you go: billed per token from a balance you top up."),
    # The same key as the Gemini voices (the "google" slot), through Google's OpenAI-compatible endpoint.
    CompatProvider("gemini", "Google Gemini", "google", "https://generativelanguage.googleapis.com/v1beta/openai",
                   ("gemini-4-hydrogen", "gemini-4-neon", "gemini-3.8-flash")),
    CompatProvider("xai", "xAI Grok", "xai", "https://api.x.ai/v1", ("grok-4.7", "grok-4.6", "grok-4.5", "grok-4.3"),
                   note="Pay as you go: billed per token."),
    CompatProvider("fireworks", "Fireworks", "fireworks", "https://api.fireworks.ai/inference/v1",
                   ("accounts/fireworks/models/glm-5p3-flash", "accounts/fireworks/models/kimi-k3",
                    "accounts/fireworks/models/glm-5p3")),
    CompatProvider("custom", "Custom OpenAI-compatible endpoint", "custom", "", custom=True, tools=False),
)}


class EndpointRefused(ValueError):
    """The custom endpoint (or what it resolves to) is not acceptable."""


# ---------------------------------------------------------------- model ids

def valid_model_id(model):
    return isinstance(model, str) and bool(MODEL_ID.match(model)) and ".." not in model and "//" not in model


def model_allowed(provider, model, settings=None):
    """The model is one this provider offers: its own list, any OpenRouter id, or the one chosen for the custom endpoint."""
    if not valid_model_id(model):
        return False
    if provider.custom:
        cfg = custom_config(settings if settings is not None else state.load_settings())
        return bool(cfg) and model == cfg["model"]
    if model in provider.models:
        return True
    return provider.any_model and bool(OPENROUTER_MODEL.match(model))


def compat_model(provider_id, settings):
    """The model to use for this provider: the user's saved choice when valid, else its first (default) model."""
    provider = COMPAT[provider_id]
    if provider.custom:
        cfg = custom_config(settings)
        return cfg["model"] if cfg else ""
    chosen = (settings.get("cloud_models") or {}).get(provider_id)
    return chosen if model_allowed(provider, chosen, settings) else provider.models[0]


def model_options(provider_id, settings):
    provider = COMPAT[provider_id]
    if provider.custom:
        cfg = custom_config(settings)
        return [cfg["model"]] if cfg else []
    options = list(provider.models)
    chosen = compat_model(provider_id, settings)
    return options if chosen in options else options + [chosen]


def tools_allowed(provider_id, settings):
    provider = COMPAT[provider_id]
    if provider.custom:
        cfg = custom_config(settings)
        return bool(cfg and cfg.get("tools"))
    return provider.tools


def is_ready(provider_id, settings):
    """Set up apart from the key: only the custom endpoint needs more (a valid URL and a model)."""
    return custom_config(settings) is not None if COMPAT[provider_id].custom else True


# ---------------------------------------------------------------- the custom endpoint

_HOST = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*$")
_PATH = re.compile(r"^(?:/[A-Za-z0-9._~-]{1,64}){0,6}/?$")
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home", ".home.arpa", ".localdomain", ".corp",
                   ".intranet", ".private", ".test", ".invalid", ".onion")
_BLOCKED_NETS = tuple(ipaddress.ip_network(net) for net in (
    "100.64.0.0/10",      # carrier-grade NAT (Tailscale's addresses live here)
    "64:ff9b::/96",       # NAT64: embeds an IPv4 address
    "2002::/16",          # 6to4: embeds an IPv4 address
    "2001::/32",          # Teredo
    "fec0::/10",          # old site-local
))


def parse_custom_url(url):
    """The normalised https base URL, or EndpointRefused. Looks only at the text (no network)."""
    text = str(url or "").strip()
    if not text or len(text) > 200 or not text.isascii() or any(ord(char) < 33 for char in text):
        raise EndpointRefused("Enter an https address like https://api.example.com/v1")
    if not text.lower().startswith("https://"):
        raise EndpointRefused("The endpoint must start with https://")
    parts = urlsplit(text)
    if "@" in parts.netloc or parts.username or parts.password:
        raise EndpointRefused("The endpoint must not contain a user name or password")
    if parts.query or parts.fragment or ";" in text or "?" in text or "#" in text or "%" in text or "\\" in text:
        raise EndpointRefused("The endpoint must be a plain address without a query, fragment or escapes")
    host = (parts.hostname or "").lower()
    if not host or "[" in parts.netloc or ":" in host:
        raise EndpointRefused("Use a host name, not an IP address")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise EndpointRefused("Use a host name, not an IP address")
    if not _HOST.match(host) or host == "localhost" or host.endswith(_LOCAL_SUFFIXES):
        raise EndpointRefused("That host name isn't a public internet address")
    try:
        port = parts.port or 443
    except ValueError as error:
        raise EndpointRefused("That port isn't valid") from error
    path = parts.path.rstrip("/")
    if not _PATH.match(path + "/") or ".." in path:
        raise EndpointRefused("That path isn't valid")
    return f"https://{host}{'' if port == 443 else f':{port}'}{path}"


def is_public_ip(address):
    """True only for an address on the public internet (not private, loopback, link-local, CGNAT, multicast...)."""
    ip = ipaddress.ip_address(address)
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.version == 6 and ip.sixtofour:
        return False
    if any(ip in net for net in _BLOCKED_NETS if net.version == ip.version):
        return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback
                                 or ip.is_link_local or ip.is_private)


def resolve_public(host, port=443, resolver=None):
    """Every address the host resolves to, all of which must be public; raises EndpointRefused otherwise."""
    resolver = resolver or socket.getaddrinfo
    try:
        found = resolver(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise EndpointRefused("That host name could not be looked up") from error
    addresses = []
    for item in found:
        address = str(item[4][0]).split("%")[0]
        if not is_public_ip(address):
            raise EndpointRefused("That host name points to a private or local address")
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise EndpointRefused("That host name could not be looked up")
    return addresses


def check_custom_endpoint(url, model, tools=False, resolver=None):
    """Validate what the user typed (text, then the DNS answer when the host resolves) and return the saved form."""
    base = parse_custom_url(url)
    if not valid_model_id(model):
        raise EndpointRefused("The model id may only use letters, digits and . _ : / @ + - (up to 128 characters)")
    parts = urlsplit(base)
    try:
        resolve_public(parts.hostname, parts.port or 443, resolver)
    except EndpointRefused as error:
        if "could not be looked up" not in str(error):
            raise  # a private answer is always refused; an offline PC may still save a well-formed address
    return {"base_url": base, "model": model, "tools": bool(tools)}


def custom_config(settings):
    """The saved custom endpoint when it is still valid text, else None."""
    saved = (settings or {}).get("custom_endpoint")
    if not isinstance(saved, dict) or not saved.get("base_url"):
        return None
    try:
        base = parse_custom_url(saved.get("base_url"))
    except EndpointRefused:
        return None
    model = saved.get("model")
    if not valid_model_id(model):
        return None
    return {"base_url": base, "model": model, "tools": saved.get("tools") is True}


# ---------------------------------------------------------------- transport

class ResponseTooLarge(httpx.TransportError):
    pass


class _Capped(httpx.SyncByteStream):
    def __init__(self, stream, limit):
        self._stream, self._limit = stream, limit

    def __iter__(self):
        total = 0
        for chunk in self._stream:
            total += len(chunk)
            if total > self._limit:
                raise ResponseTooLarge(f"The response is larger than {ASSISTANT_NAME} accepts")
            yield chunk

    def close(self):
        self._stream.close()


class SafeTransport(httpx.BaseTransport):
    """For the custom endpoint: only the saved host, only https, every request resolved and pinned to a public address,
    redirects left alone (the client doesn't follow them) and the response size capped."""

    def __init__(self, host, inner=None, resolver=None, max_bytes=MAX_RESPONSE_BYTES):
        self.host, self.resolver, self.max_bytes = host, resolver, max_bytes
        self.inner = inner or httpx.HTTPTransport()

    def handle_request(self, request):
        url = request.url
        if url.scheme != "https" or url.host != self.host:
            raise EndpointRefused(f"{ASSISTANT_NAME} only talks to the saved endpoint")
        addresses = resolve_public(self.host, url.port or 443, self.resolver)
        request.extensions = {**request.extensions, "sni_hostname": self.host}  # certificate is checked for the name
        last = None
        for address in addresses:
            request.url = url.copy_with(host=address)   # Host header keeps the name; the connection goes to the IP
            try:
                response = self.inner.handle_request(request)
            except httpx.ConnectError as error:
                last = error
                continue
            declared = response.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > self.max_bytes:
                response.close()
                raise ResponseTooLarge(f"The response is larger than {ASSISTANT_NAME} accepts")
            return httpx.Response(response.status_code, headers=response.headers,
                                  stream=_Capped(response.stream, self.max_bytes), extensions=response.extensions)
        raise last

    def close(self):
        self.inner.close()


# ---------------------------------------------------------------- the engine

def _split(base_url):
    parts = urlsplit(base_url)
    return f"{parts.scheme}://{parts.netloc}", parts.path.rstrip("/")


def make_compat_engine(provider_id, model, settings=None, *, transport=None, resolver=None):
    """The engine for one of these providers. transport/resolver exist for tests (httpx.MockTransport, a fake DNS)."""
    from openjarvis.engine._openai_compat import _OpenAICompatibleEngine

    from .secret_store import get_secret

    strict_local.guard("cloud_brain", provider_id)
    provider = COMPAT[provider_id]
    settings = settings if settings is not None else state.load_settings()
    key = get_secret(provider.secret)
    if not key:
        raise RuntimeError(f"No {provider.label} API key is stored. Add it in Settings > Your keys.")
    if provider.custom:
        cfg = custom_config(settings)
        if not cfg:
            raise RuntimeError("The custom endpoint isn't set up. Add it in Settings > Your keys.")
        base_url = cfg["base_url"]
    else:
        base_url = provider.base_url
    if not model_allowed(provider, model, settings):
        raise RuntimeError("Cloud model is outside the allowlist.")
    host, prefix = _split(base_url)
    headers = {"Authorization": f"Bearer {key}"}
    if provider.custom:
        client = httpx.Client(
            base_url=host, headers={**headers, "Accept-Encoding": "identity"}, timeout=TIMEOUT, follow_redirects=False,
            transport=SafeTransport(urlsplit(host).hostname, inner=transport, resolver=resolver))
    else:
        client = httpx.Client(base_url=host, headers=headers, timeout=TIMEOUT, follow_redirects=False,
                              transport=transport)
    offers_tools = tools_allowed(provider_id, settings)

    class CompatEngine(_OpenAICompatibleEngine):
        engine_id = provider_id
        _default_host = host
        _api_prefix = prefix

        def __init__(self):
            super().__init__(host=host, api_key=key, timeout=60)
            self._client.close()
            self._client = client

        def _resolve_model_id(self, name):
            return name

        async def stream(self, *args, **kwargs):  # Jarvis only uses generate(); the shared async client isn't pinned
            raise RuntimeError("Streaming isn't supported for this provider.")
            yield  # pragma: no cover

        async def stream_full(self, *args, **kwargs):
            raise RuntimeError("Streaming isn't supported for this provider.")
            yield  # pragma: no cover

        def generate(self, messages, *, model, **kwargs):
            strict_local.guard("cloud_brain", provider_id)
            if state.paused():
                raise RuntimeError(f"{ASSISTANT_NAME} is paused.")
            if not model_allowed(provider, model, settings):
                raise RuntimeError("Cloud model is outside the allowlist.")
            kwargs.pop("think", None)
            kwargs.pop("num_ctx", None)
            if not offers_tools:   # chat-only: no tool is ever sent to it
                kwargs.pop("tools", None)
                kwargs.pop("tool_choice", None)
            try:
                return super().generate(messages, model=model, **kwargs)
            except Exception as error:  # noqa: BLE001 - say what happened; never fall back silently
                raise RuntimeError(_failure(provider.label, error, key)) from None

    return CompatEngine()


_NOTE = " Switch the brain to Local or try again. Nothing was sent to the local model instead."


def _failure(label, error, key):
    """A short, safe reason: never the provider's response body (it can echo a key) and never the key itself."""
    if isinstance(error, EndpointRefused):
        reason = str(error)
    else:
        status = re.search(r"returned HTTP (\d{3})", str(error))
        code = int(status.group(1)) if status else 0
        if code in (401, 403):
            reason = "the API key was rejected"
        elif code == 429:
            reason = "the rate limit was reached; wait a minute"
        elif code == 402:
            reason = "the account has no balance or credit left"
        elif code:
            reason = f"it returned an error ({code})"
        elif isinstance(error, ResponseTooLarge):
            reason = "the response was too large"
        else:
            reason = "it could not be reached"
    text = f"The {label} cloud brain is unavailable: {reason}.{_NOTE}"
    return text.replace(key, "***") if key else text
