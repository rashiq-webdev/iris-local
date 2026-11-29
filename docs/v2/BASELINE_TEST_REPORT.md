# Baseline test report (before any Jarvis 2.0 change)

Taken 2026-11-26 on branch `jarvis-v2`, created from `main` at `f29642d`. No v2 code changes had been made yet.
Raw logs are kept outside the repo, in `%LOCALAPPDATA%\OpenJarvisLocal\v2-baseline\`:
`compileall.txt`, `unittest.txt`, `live-tool-call.json`, `e2e.txt`, `android-build.txt`, `pip-freeze.txt`.

## Machine

| Item | Value | Source |
|---|---|---|
| CPU | Intel Core i9-14900HX | `Win32_Processor` |
| RAM | 31.7 GB | `Win32_ComputerSystem` |
| GPU | NVIDIA GeForce RTX 4070 Laptop, 8188 MiB, driver 616.56 | `nvidia-smi` |
| OS | Windows 11 Home 10.0.26200 | environment |
| Python | 3.11.9 (venv `%LOCALAPPDATA%\OpenJarvisLocal\venv`, 132 packages) | `pip freeze` |
| Local model | `qwen3.5:9b` on the dedicated Ollama listener `127.0.0.1:11436` | `/api/tags` |

## Results

| Check | Command | Result | Time |
|---|---|---|---|
| Byte-compile everything | `python -m compileall -q .` | **PASS** | — |
| Unit tests (3 modules) | `python -m unittest discover -s tests -v` | **158 / 158 PASS** | 55.8 s |
| Live local-model tool call | `scripts\jarvis.ps1 --json "What is Claude status?"` | **PASS** (`claude_status_check` success) | ~15 s |
| End-to-end natural language | `python tests\e2e_natural_language.py` | **15 / 17 PASS** | 97 s |
| Android debug build | `android\gradlew.bat assembleDebug` | **PASS** (warns: Gradle features deprecated for 9.0) | 26 s |

### End-to-end failures (pre-existing, not caused by v2)

| Case | Prompt | Why it failed | Classification |
|---|---|---|---|
| 13 | Search the web for the Ollama GitHub repository | `web_search` was rate-limited by the external search provider; Jarvis recovered by opening the URL directly, but the case expects `web_search=ok` | External dependency; the test is flaky by design |
| 16 | Run the PowerShell command Get-Date | `run_shell` was denied: shell commands need an interactive approval and the suite runs unattended | The test's expectation conflicts with the approval rule. The rule is correct; the test should assert the denial or supply a scoped grant |

## Not covered by the baseline

- The phone side (Android app wake word, phone brain, accessibility control) has **no automated tests**. It was verified by hand on the device only.
- `tests/agent_eval.py` (the 10 live agent tasks run through the server) was not run. It drives the real desktop and needs the user present.
- The voice pipeline (Whisper / Kokoro on the GPU) is only covered by unit tests with mocks. No audio round-trip test exists.
- The unlock service (`unlock_agent.py`, SYSTEM) is covered by unit tests only. A real power-on sign-in has not been observed.

Every later v2 step must keep these numbers or better: 158/158 unit tests, the live tool call, the Android build, and E2E ≥ 15/17 with cases 13 and 16 explained.
