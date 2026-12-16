"""Security checks for Jarvis (Jarvis 2.0 milestone 8.3). Runs in CI and on the PC; exits non-zero on any finding.

    python scripts/security_check.py            # all checks
    python scripts/security_check.py --static   # without the security test suite

1. Secrets: no real-looking API keys or private keys in any file git tracks. Test fixtures use obviously fake
   values (sequential letters/digits), which are recognised and skipped.
2. Code rules (Python AST, every tracked file outside tests/): no shell=True, eval/exec, os.system, pickle/marshal
   loads, yaml.load, or disabled TLS verification; every subprocess call passes creationflags (AGENTS.md: Jarvis
   runs windowless, and a console tool would pop up a window).
3. The security test suite: approvals, the broker, untrusted-content gates, MCP, skills, memory, diagnostics privacy,
   routing privacy, signed decisions, device sessions.
"""
import argparse
import ast
from pathlib import Path
import re
import subprocess
import sys
import unittest

PROJECT = Path(__file__).resolve().parents[1]
SECRET_PATTERNS = {
    "Anthropic key": r"sk-ant-[A-Za-z0-9_\-]{20,}",
    "OpenAI-style key": r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}",
    "Groq key": r"\bgsk_[A-Za-z0-9]{40,}",
    "Google API key": r"\bAIza[0-9A-Za-z_\-]{35}\b",
    "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{36,}\b",
    "AWS access key": r"\bAKIA[0-9A-Z]{16}\b",
    "Slack token": r"\bxox[abpr]-[0-9A-Za-z\-]{20,}",
    "Private key": r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----\s*\n[A-Za-z0-9+/=]{40,}",
}
FAKE = re.compile(r"abcdefgh|0123456|1234567|xxxxxx|example|fake|dummy|placeholder", re.I)
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".onnx", ".bin", ".gguf", ".zip", ".jar", ".keystore",
                 ".so", ".dll", ".exe", ".pdf", ".woff", ".woff2", ".ttf", ".mp3", ".wav"}
SECURITY_TESTS = ("tests.test_permissions", "tests.test_connect_devices", "tests.test_connect_pairing", "tests.test_connect_pairing_proof", "tests.test_connect_lan", "tests.test_video_stream", "tests.test_privacy_mode", "tests.test_connect_files", "tests.test_connect_notifications", "tests.test_connect_clipboard", "tests.test_connect_mirror", "tests.test_connect_continuity", "tests.test_connect_calls", "tests.test_models", "tests.test_api_v1", "tests.test_mcp", "tests.test_skill_store", "tests.test_memory", "tests.test_diagnostics",
                  "tests.test_routing_eval")
SECURITY_NAMES = re.compile(r"approv|broker|taint|untrusted|sign|secret|pin|private|risk|device|session|redact|"
                            r"cancel|paused|emergency|consent|grant|helper|leak|outbound|unattended|lock", re.I)


# Reviewed exceptions to the code rules: (file, message prefix) -> why it is safe. Add one only with a reason.
ALLOWED = {
    ("jarvis_core/phone_addresses.py", "TLS verification turned off"):
        "_probe(verify=False) only reads the certificate fingerprint of Iris's own listener and accepts it only when "
        "it equals connect_lan.fingerprint() (a pin); it sends no secrets",
}


def tracked(pattern=None):
    args = ["git", "ls-files"] + ([pattern] if pattern else [])
    return [PROJECT / name for name in subprocess.run(args, cwd=PROJECT, capture_output=True, text=True, check=True,
                                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                                                      ).stdout.splitlines()]


def check_secrets():
    findings = []
    for path in tracked():
        if path.suffix.casefold() in SKIP_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for label, pattern in SECRET_PATTERNS.items():
            for match in re.finditer(pattern, text):
                if FAKE.search(match.group(0)):
                    continue
                line = text.count("\n", 0, match.start()) + 1
                findings.append(f"{path.relative_to(PROJECT)}:{line}: possible {label} ({match.group(0)[:8]}...)")
    return findings


def check_code():
    findings = []
    for path in tracked("*.py"):
        relative = path.relative_to(PROJECT).as_posix()
        if relative.startswith("tests/") or not path.is_file():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func)
            keywords = {keyword.arg: ast.unparse(keyword.value) for keyword in node.keywords}
            where = f"{relative}:{node.lineno}"
            if name.startswith("subprocess.") and name.rsplit(".", 1)[-1] in ("run", "Popen", "call", "check_output",
                                                                              "check_call"):
                if keywords.get("shell") not in (None, "False"):
                    findings.append(f"{where}: subprocess with shell=True")
                if "creationflags" not in keywords and None not in keywords:  # None = **kwargs passed through
                    findings.append(f"{where}: subprocess call without creationflags (pops up a console window)")
            if name in ("eval", "exec", "os.system", "pickle.load", "pickle.loads", "marshal.loads"):
                findings.append(f"{where}: {name}()")
            if name.endswith("yaml.load") and "Loader" not in keywords:
                findings.append(f"{where}: yaml.load without a safe loader")
            if keywords.get("verify") == "False":
                findings.append(f"{where}: TLS verification turned off")
    return [f for f in findings if not any(f.startswith(file + ":") and message in f for (file, message) in ALLOWED)]


def run_security_tests():
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    sys.path.insert(0, str(PROJECT))
    for module in SECURITY_TESTS:
        suite.addTests(loader.loadTestsFromName(module))

    def pick(tests):
        for test in tests:
            if isinstance(test, unittest.TestSuite):
                yield from pick(test)
            elif SECURITY_NAMES.search(test.id()):
                yield test

    suite.addTests(pick(loader.loadTestsFromName("tests.test_core")))
    suite.addTests(pick(loader.loadTestsFromName("tests.test_tasks")))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return [] if result.wasSuccessful() else [f"{len(result.failures) + len(result.errors)} security test(s) failed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--static", action="store_true", help="only the secret scan and the code rules")
    args = parser.parse_args()
    findings = []
    for label, check in (("secrets", check_secrets), ("code rules", check_code)):
        found = check()
        print(f"{label}: {'ok' if not found else f'{len(found)} finding(s)'}")
        findings += found
    if not args.static:
        found = run_security_tests()
        print(f"security tests: {'ok' if not found else found[0]}")
        findings += found
    for finding in findings:
        print("  -", finding)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
