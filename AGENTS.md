# Notes for coding agents working on local-jarvis

- Local inference is the default: the dedicated Ollama listener `127.0.0.1:11436` and the approved local models.
  The user chose (2026-11-22) an optional cloud brain (Groq / Claude via `jarvis_core/runtime.py`) behind the
  privacy guard. On 2026-12-03 the owner also asked for more providers by API key: the OpenAI-compatible ones in
  `jarvis_core/cloud_compat.py` (OpenRouter, Cerebras, Mistral, Together, DeepSeek, Gemini, xAI, Fireworks and a Custom
  https endpoint), wired exactly like Groq. Still no silent fallbacks and no keys in files (keys live in Credential
  Manager); a new provider goes through `ensure_cloud_allowed`, `CLOUD_SAFE_TOOLS` and `PRIVATE_HINTS`, never around them.
- Skills live in `jarvis_skills/<name>/SKILL.md` (see `jarvis_core/skills.py`); they may only reference existing tools.
- Keep ADB on port 5038. Test Android with `--dry-run` or mocks; never place real calls or send messages in tests.
- Every new model-facing capability is a `ToolDef` in `jarvis_core/tools_*.py` with a strict schema and a risk
  tier computed from its arguments. Do not call tools around the broker, and do not let a tool change settings.
- Runtime data belongs in `%LOCALAPPDATA%\OpenJarvisLocal`, never in this folder.
- The venv has `onnxruntime-gpu==1.23.2` (CUDA 12; the newest that works with the installed nvidia-*-cu12 wheels)
  instead of `onnxruntime`, so Kokoro speaks on the RTX 4070 (2026-11-25). Never `pip install onnxruntime` or let a
  dependency pull it in: it overwrites the same `onnxruntime` folder with a CPU-only build. `pip check` complaining
  that faster-whisper/kokoro-onnx/openwakeword "require onnxruntime" is expected.
- Python: `%LOCALAPPDATA%\OpenJarvisLocal\venv\Scripts\python.exe`. Run `.\scripts\verify.ps1` (unit + live
  tool call) and `-EndToEnd` for behaviour changes. In Windows PowerShell 5.1 do not pipe test runs through
  `2>&1` inside a script with `ErrorActionPreference=Stop`; unittest writes to stderr.
- `reminders.py`, `notify.py` and the monitor run under system Python with the standard library only.
- Don't edit source files with Windows PowerShell `Get-Content -Raw` + `Set-Content`: it reads UTF-8 as ANSI and
  corrupts characters such as — · … (this happened once; fixed 2026-11-22). Use a proper editor or Python with
  `encoding="utf-8"`.
- Always pass `creationflags=subprocess.CREATE_NO_WINDOW` to subprocess calls: Jarvis runs windowless and console
  tools otherwise pop up Windows Terminal windows.
- Update docs/v2/IMPLEMENTATION_STATUS.md (with evidence) when a milestone changes state; the root IMPLEMENTATION_STATUS.md is 1.x history.
- Jarvis 2.0 work happens on branch jarvis-v2 in a separate worktree; the OneDrive folder is the live install (server and Claude Code hooks run from it) and stays on main.
- Phone builds (2026-12-03, battery): install `assembleFast`, not `assembleDebug`, on the owner's phone. The debug build is
  debuggable, and Android never fully compiles a debuggable app: the listening process used 56% of a CPU core
  half-compiled (JIT + garbage collection running all the time) and 25% compiled. After `adb install -r`, run
  `adb shell cmd package compile -m speed -f com.jarvis.local` (a plain install leaves it `verify`, compiled only by
  the nightly job while charging) and restart the app. `fast` is signed with the debug key, so it installs over the
  debug build and keeps the pairing. It has no WebView inspection or card test (those are debug-only).
