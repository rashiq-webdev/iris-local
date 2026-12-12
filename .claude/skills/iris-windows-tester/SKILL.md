---
name: iris-windows-tester
description: Test the IRIS Windows installer, set-up script, server, update and uninstall on a clean Windows machine that is not the owner's PC (hosted AppVeyor VM, or Windows Sandbox / a VM when available). Use for clean-install, Beta 1 to Beta 2 update and Ollama/model-download checks.
---

# IRIS Windows tester

## Activate when
A task needs the Windows installer or the PC server exercised on a machine with nothing installed: clean install, uninstall, reinstall, update from the published Beta 1, hardware recommendation, Ollama install, model download, first answer.

## Hard rules
- Never install, update or uninstall IRIS on the owner's Windows PC. Never restart it or change host security without approval.
- Label evidence: hosted-CI-VM, Windows Sandbox, VM, physical PC. A hosted VM has no GPU, microphone or screen to click.
- Tokens (AppVeyor, GitHub) come from the owner's session and are never written to files, logs or reports. The owner should rotate any token pasted in chat.
- Delivering an unsigned candidate to the VM: a temporary secret gist (base64 parts, SHA-256 checked in the VM). Delete the gist afterwards (`gh gist delete <id> --yes`). Publishing, pushing and release edits need the owner's approval.

## Tools (all in this repo)
- `scripts/testing/windows-sandbox.ps1 -Preflight` reports whether Windows Sandbox can run here (it exits 2, "BLOCKED", on Windows Home).
- `scripts/testing/appveyor-beta2-full.yml`: the whole sequence for the Beta 2 candidate (install, set-up script, health, sign-in, recommendation, bad-model refusal, kill and recover, uninstall, reinstall, Beta 1 to Beta 2 update, Ollama, model download, first CPU answer). Set `$gist` and `$b2sha` at the top first. `appveyor-clean-install.yml`, `appveyor-setup.yml` cover Beta 1.
- `scripts/testing/build-beta2-candidate.ps1` builds the unsigned installer without npm. Run the privacy scripts (`check_release_privacy.py`) on it before uploading.
- `clean-install-test.ps1` and `upgrade-test.ps1` are the in-guest scripts for a Sandbox or VM (not yet run in a guest).

## Workflow
1. Build the candidate; hash it; privacy-check it.
2. Upload as a secret gist; put the gist id and hash into the YAML.
3. PUT the YAML to `/api/projects/<account>/<project>/settings/yaml`, POST `/api/account/<account>/builds`, poll the build, fetch `/api/buildjobs/<id>/log`.
4. Read the `RESULT` lines; copy the log to `docs/testing/evidence/`; update `docs/testing/WINDOWS_SANDBOX_REPORT.md` and `docs/release/CLEAN_INSTALL_TEST.md`.
5. Delete the gist. Commit locally.

## Known traps
Windows PowerShell 5.1: script-block certificate callbacks break web calls (use curl.exe), `Start-Process -Wait` also waits for child processes, `$ProgressPreference` slows big downloads. A test that picks the model must select it first (POST `/api/v1/models/choice`), as the wizard does. Server health is plain HTTP on 127.0.0.1:8765.
