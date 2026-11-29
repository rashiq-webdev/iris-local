# Windows Sandbox fresh-install test

Run from the repository root in 64-bit Windows PowerShell with Git on `PATH`
and Windows Sandbox already enabled.

```powershell
.\scripts\sandbox\start-install-test.ps1
```

The launcher uses the local Jarvis venv to stage the payload. Pass
`-Python C:\path\to\python.exe` to use another host Python 3.11 interpreter.
The launcher checks Sandbox availability before staging. Enabling Windows
Sandbox requires administrator rights and is the owner's decision.

The launcher creates a unique run folder under `%TEMP%` and generates a `.wsb`
with absolute host paths. Sandbox maps the staged payload read-only and the
results folder read-write. The guest uses networking to download the pinned
Python package and install the core packages. The install check exercises the
app in-process. Uninstall runs even if install or its check fails.

Keep the Sandbox window open until the launcher prints `summary.json`.
Look for that file and `transcript.txt` under `results` in the printed run
folder. A failed or skipped step causes the launcher to exit with code 1.
Use `-TimeoutMinutes` to change the default 30-minute wait. On timeout, the
launcher reports the results path and leaves the Sandbox window available for
diagnosis. Close Sandbox before deleting the run folder.
