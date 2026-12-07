"""Error taxonomy of the Help Center: raw error codes and messages -> a plain-language explanation.

    explain_error(raw) -> {code, category, what_happened, why, what_to_do, retry, help_article_id, is_security,
                           known, technical_details}

Deterministic and offline: ordered pattern rules, no model. Rules that are about SECURITY (certificate and checksum
failures, 401/403, local-only mode) come first and are never described as network trouble or offered a blind retry.
An error that matches no rule is reported as unknown, with its sanitized details kept.

``sanitize_text`` is the one scrubber shared with help_diagnostics: paths, user names, IP addresses, host names, URLs,
e-mail addresses, Wi-Fi names and anything that looks like a key or token never appear in technical_details.
"""
import os
import re

from . import help_brand

MAX_DETAILS = 300
MAX_INPUT = 2000  # longer input is cut before any pattern runs: keeps the scrubber fast and bounded

_SECRET_PATTERNS = [
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{16,}|AKIA[A-Z0-9]{16}|"
               r"AIza[\w-]{30,}|xox[abprs]-[\w-]{10,}|hf_[A-Za-z0-9]{20,}|tskey-[\w-]{10,}|gsk_[A-Za-z0-9]{20,})"),
    re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"),
]
_KEYVALUE = re.compile(r"(?i)\b(pin|password|passwd|pwd|token|secret|api[_-]?key|authorization|cookie|session|pairing code|one-time code)"
                       r"(\s*[:=]\s*|\s+is\s+)([^\s\"',;}]{3,})")
_URL = re.compile(r"(?i)\b[a-z][a-z0-9+.-]{1,15}://[^\s\"'<>)]+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_WIN_PATH = re.compile(r"(?:(?<![A-Za-z])[A-Za-z]:[\\/]|\\\\[\w.$-]+\\)[^\s\"'<>|*?]*")
_UNIX_PATH = re.compile(r"(?<![\w.])/(?:[\w.~-]+/)+[\w.~-]*")
_IPV4 = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?(?![\w.]*\w)")
_IPV6 = re.compile(r"(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![\w:])")
_HOST = re.compile(r"(?i)\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.(?:ts\.net|local|lan|internal|home|duckdns\.org|com|net|org|io|dev|co)\b")
_SSID = re.compile(r"(?i)\b(ssid|wi-?fi(?: name)?|network name)(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|\S+)")
_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_LONG_TOKEN = re.compile(r"\b[A-Za-z0-9+/_-]{32,}={0,2}")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def sanitize_text(value, limit=MAX_DETAILS):
    """Make a free-text error safe to show and to put in a diagnostic snapshot."""
    text = _CONTROL.sub(" ", str(value)[:MAX_INPUT])
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("<secret>", text)
    text = _KEYVALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", text)
    text = _URL.sub("<url>", text)
    text = _EMAIL.sub("<email>", text)
    text = _SSID.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", text)
    text = _WIN_PATH.sub("<path>", text)
    text = _MAC.sub("<mac>", text)
    text = _IPV6.sub("<ip>", text)
    text = _IPV4.sub("<ip>", text)
    text = _UNIX_PATH.sub("<path>", text)
    text = _HOST.sub("<host>", text)
    text = _LONG_TOKEN.sub("<secret>", text)
    for name in (os.environ.get("USERNAME"), os.environ.get("USER")):
        if name and len(name) >= 3:
            text = re.sub(re.escape(name), "<user>", text, flags=re.I)
    text = " ".join(text.split())
    return text[:limit]


# --- rules -----------------------------------------------------------------------------------------------------------
# (id, category, is_security, regex or None, status codes, retry, article, what_happened, why, what_to_do)
# retry: "yes" (safe to try again now), "after_fix" (only after doing the steps), "no" (do not retry blindly)
def _rule(rule_id, category, security, pattern, statuses, retry, article, what, why, todo):
    return {"id": rule_id, "category": category, "security": security, "regex": re.compile(pattern, re.I) if pattern else None,
            "statuses": set(statuses), "retry": retry, "article": article, "what_happened": what, "why": why,
            "what_to_do": list(todo)}


RULES = [
    _rule("local_only_blocked", "policy", True, r"local-only mode is on|local_only|strict local", (), "no",
          "sec.cloud-off-by-default",
          "A request was stopped because strict local-only mode is on.",
          "You (or someone with access to this PC) turned on local-only mode, which keeps everything on your PC.",
          ["Nothing is wrong. Turn local-only mode off in Settings only if you want cloud AI again."]),
    _rule("tls_failure", "security", True, r"certificate|ssl|tls|handshake|self.signed|CERTIFICATE_VERIFY", (), "no",
          "sec.where-data-lives",
          "A secure connection could not be verified, so it was refused.",
          "The server's identity could not be confirmed. This is a security check, not a slow network.",
          ["Do not turn off certificate checks.", "Check the date and time on this device.",
           "If you are on a public or work network, try your own network."]),
    _rule("integrity_failure", "security", True, r"sha-?256|checksum|digest mismatch|hash mismatch|signature (?:is )?(?:invalid|bad|mismatch)|"
          r"integrity", (), "no", "inst.update-failure",
          "A downloaded file did not match its expected checksum or signature and was rejected.",
          "The file may be damaged or may not be the file that was published. It was not installed.",
          ["Do not install the file by hand.", "Delete the download and start it again from the official place.",
           "If it fails again, report it: do not work around the check."]),
    _rule("mic_permission", "permission", False, r"RECORD_AUDIO|microphone (?:permission|access)|NotAllowedError|mic(?:rophone)? (?:is )?(?:blocked|denied)",
          (), "after_fix", "voice.cannot-hear-me", "The microphone is not allowed.",
          "The device blocks the app from using the microphone.", ["Allow the microphone for the app in the device settings."]),
    _rule("overlay_permission", "permission", False, r"SYSTEM_ALERT_WINDOW|overlay permission|display over other apps", (), "after_fix",
          "comp.overlay-permission", "The floating button is not allowed to appear over other apps.",
          "Android has the permission 'Display over other apps' turned off for the app.",
          ["Turn on 'Display over other apps' for the app in Android settings."]),
    _rule("unauthorized", "auth", True, r"\b401\b|unauthori[sz]ed|not signed in|sign.?in required|invalid (?:token|session)|session expired",
          (401,), "after_fix", "con.pairing-failed",
          "A sign-in or key was not accepted: this device's sign-in to the PC, or the API key of a cloud provider.",
          "The saved sign-in or key is missing, expired, revoked or wrong. This is not a network problem.",
          ["If this device talks to your PC: pair it again (it may have been revoked), and check My devices for devices you do not recognise.",
           "If a cloud provider answered: check or replace the API key in Settings under Your keys."]),
    _rule("forbidden", "permission", True, r"\b403\b|forbidden|not allowed|permission denied by|grant required|missing grant|"
          r"not permitted|refused by the broker", (403,), "after_fix", "con.device-permissions",
          "The PC understood the request and refused it.",
          "This device or key is not allowed to do that (a permission is off, the mode is too strict, an approval was needed, or the cloud provider's account does not allow it). This is not a network problem.",
          ["If this device talks to your PC: open My devices and check what it may do. If a cloud provider answered: check your account and key with that provider.", "Turn the permission on only if you want it.",
           "Do not retry: the answer will be the same until a permission changes."]),
    _rule("payload_too_large", "request", False, r"\b413\b|payload too large|request entity too large|too large", (413,), "after_fix",
          "con.file-transfer", "What you sent was too big.", "The server limits the size of one request.",
          ["Send a smaller item, or use file transfer for big files."]),
    _rule("unsupported_media", "request", False, r"\b415\b|unsupported media|unsupported file type", (415,), "after_fix",
          "con.file-transfer", "That kind of file or data is not accepted.", "The server only accepts certain types here.",
          ["Use a supported file type."]),
    _rule("rate_limited", "service", False, r"\b429\b|rate.?limit|too many requests|quota", (429,), "yes",
          "ai.cloud-brain", "The service asked you to slow down.",
          "A cloud provider (or {product} itself) limits how many requests you can make in a short time. Nothing was re-routed to another service.",
          ["Wait a minute and try again.", "Use the local model if you do not need the cloud."]),
    _rule("model_missing", "model", False, r"model .{0,60}not found|no such model|model not installed|manifest .{0,40}(?:unknown|not found)|"
          r"pull model|try pulling it first", (), "after_fix", "ai.no-model-installed",
          "The AI model that was asked for is not installed on this PC.",
          "{product} only uses models that are already downloaded on your PC.",
          ["Open the AI Hub and install a model that fits your PC.", "Then try again."]),
    _rule("out_of_memory", "resources", False, r"out of memory|insufficient memory|not enough memory|requires more system memory|"
          r"cuda error: out of memory|MemoryError|\boom\b", (), "after_fix", "ai.no-compatible-model",
          "There was not enough memory to run this.", "The model or the task needs more memory than is free right now.",
          ["Close other big programs and try again.", "Choose a smaller model in the AI Hub."]),
    _rule("disk_full", "resources", False, r"ENOSPC|no space left|disk (?:is )?full|insufficient (?:disk|storage)|not enough (?:disk|space|storage)",
          (507,), "after_fix", "ai.insufficient-storage",
          "There is not enough free storage.", "The drive that holds the models or downloads is full.",
          ["Free some space, or delete models you do not use in the AI Hub.", "Then start the download again; it resumes."]),
    _rule("file_access", "resources", False, r"EACCES|EPERM|access is denied|permission denied|WinError 5\b", (), "after_fix",
          "tr.general", "A file or folder could not be opened.",
          "Windows (or Android) did not allow access to it, or another program has it open.",
          ["Close other programs that may use the file.", "Check that the folder is one {product} is allowed to use."]),
    _rule("engine_refused", "engine", False, r"(?:ECONNREFUSED|connection refused|WinError 10061|actively refused).{0,200}(?:11436|ollama)|"
          r"(?:11436|ollama).{0,200}(?:ECONNREFUSED|connection refused|WinError 10061|actively refused)", (), "after_fix",
          "ai.engine-unavailable", "The local AI engine did not answer.",
          "The program that runs the AI (Ollama on this PC) is not running or is still starting.",
          ["Wait about a minute if the PC just started.", "Open the AI Hub overview and check whether Ollama is running.", "Restart {product}."]),
    _rule("connection_refused", "network", False, r"ECONNREFUSED|connection refused|WinError 10061|actively refused|failed to establish a new connection",
          (), "after_fix", "con.phone-cannot-connect", "The connection was refused.",
          "Nothing is listening at that address: {product} on the PC may be closed, or the address is wrong.",
          ["Make sure {product} is running on the PC.", "Check the PC address in the phone app."]),
    _rule("dns_failure", "network", False, r"ENOTFOUND|EAI_AGAIN|getaddrinfo|name or service not known|nodename nor servname|"
          r"could not resolve|temporary failure in name resolution|unknownhost", (), "yes", "con.network-timeout",
          "A name could not be looked up.", "This device could not turn a web name into an address: usually no internet.",
          ["Check that this device is online.", "Try again in a moment."]),
    _rule("timeout", "network", False, r"ETIMEDOUT|timed? ?out|timeout|deadline exceeded|\b408\b|\b504\b|ReadTimeout|ConnectTimeout",
          (408, 504), "yes", "con.network-timeout", "It took too long and was given up.",
          "The other side did not answer in time: a slow or lost connection, a sleeping PC, or a busy computer.",
          ["Check that both devices are online and the PC is awake.", "Try again.", "If it keeps happening, see the connection checks."]),
    _rule("connection_reset", "network", False, r"ECONNRESET|connection reset|broken pipe|connection (?:was )?closed|remote end closed|EPIPE",
          (), "yes", "con.phone-cannot-connect", "The connection dropped.", "The link was cut part-way (network change, sleep, or a restart).",
          ["Try again.", "If it repeats, check the network between the devices."]),
    _rule("pairing_problem", "pairing", False, r"pairing (?:code )?(?:expired|failed|invalid)|invalid pairing|pair.{0,20}expired|wrong code",
          (), "after_fix", "con.pairing-failed", "Pairing did not complete.",
          "The code expires after 5 minutes, works once, and a few wrong tries cancel it.",
          ["On the PC choose Pair again to get a new code.", "Enter the new code within 5 minutes."]),
    _rule("server_error", "service", False, r"\b50[023]\b|internal server error|bad gateway|service unavailable", (500, 502, 503), "yes",
          "tr.general", "The service had a problem on its side.",
          "The server answered with an error. If it was just started, a model may still be loading.",
          ["Wait a moment and try again.", "If it keeps failing, restart {product}."]),
    _rule("not_found", "request", False, r"\b404\b|not found", (404,), "after_fix", "tr.general", "That item was not found.",
          "The address or item does not exist (any more).", ["Refresh the screen and try again."]),
    _rule("bad_request", "request", False, r"\b(?:400|422)\b|bad request|unprocessable|invalid (?:request|argument|input)", (400, 422), "after_fix",
          "tr.general", "The request was not understood.", "Something in it was missing or not in the right form.",
          ["Check what you entered and try again."]),
]
UNKNOWN = {"id": "unknown", "category": "unknown", "what_happened": "Something went wrong, and Help does not recognise this error.",
           "why": "The cause is unknown. Nothing was guessed.", "retry": "after_fix", "article": "tr.general",
           "what_to_do": ["Try the action once more.", "If it repeats, open the troubleshooting article and keep the technical details."]}


def _normalise(raw):
    """(status, code, text) from an exception, a status int, a string or a dict with code/status/message."""
    status = code = None
    parts = []
    if isinstance(raw, bool):
        raw = None
    if isinstance(raw, int):
        status = raw
    elif isinstance(raw, BaseException):
        parts += [type(raw).__name__, str(raw)]
        errno_name = getattr(raw, "errno", None)
        if isinstance(errno_name, int):
            import errno as _errno
            code = _errno.errorcode.get(errno_name)
    elif isinstance(raw, dict):
        for key in ("status", "status_code", "http_status"):
            if isinstance(raw.get(key), int) and not isinstance(raw.get(key), bool):
                status = raw[key]
        if isinstance(raw.get("code"), str):
            code = raw["code"]
        for key in ("message", "error", "detail", "reason"):
            if isinstance(raw.get(key), (str, int)):
                parts.append(str(raw[key]))
    elif raw is not None:
        parts.append(str(raw))
    text = " ".join(parts)
    if code:
        text = f"{code} {text}"
    if status is not None:
        text = f"{status} {text}"
    return status, code, text


def explain_error(raw, *, retried=0):
    """Map a raw error to the plain-language record. Never raises."""
    status, code, text = _normalise(raw)
    haystack = text[:2000]
    chosen = None
    for rule in RULES:
        if (status is not None and status in rule["statuses"]) or (rule["regex"] and rule["regex"].search(haystack)):
            chosen = rule
            break
    details = sanitize_text(text)
    if chosen is None:
        return {"code": UNKNOWN["id"], "category": UNKNOWN["category"], "what_happened": UNKNOWN["what_happened"],
                "why": UNKNOWN["why"], "what_to_do": list(UNKNOWN["what_to_do"]), "retry": UNKNOWN["retry"],
                "help_article_id": UNKNOWN["article"], "is_security": False, "known": False, "technical_details": details}
    return {"code": chosen["id"], "category": chosen["category"], "what_happened": help_brand.fill(chosen["what_happened"]),
            "why": help_brand.fill(chosen["why"]), "what_to_do": [help_brand.fill(t) for t in chosen["what_to_do"]], "retry": chosen["retry"], "help_article_id": chosen["article"],
            "is_security": chosen["security"], "known": True, "technical_details": details}


RULE_IDS = tuple(rule["id"] for rule in RULES)
ARTICLE_IDS = frozenset([rule["article"] for rule in RULES] + [UNKNOWN["article"]])
