# Windows Sandbox report

Build revision of the harness: local branch `feat/aurora-android-ui` at 39dcbc3 plus the uncommitted `scripts/testing/*.ps1`.
Date: 2026-12-11. Evidence label: **host inspection and installer download only. No Sandbox session has run.**

## Host check (actual output of `scripts/testing/windows-sandbox.ps1 -Preflight`)

| Item | Result |
|---|---|
| Windows edition | Windows 11 Home Single Language, build 26300 |
| Windows Sandbox | **Not available.** `WindowsSandbox.exe` and `wsb.exe` do not exist. Sandbox needs Pro, Enterprise or Education. |
| Optional feature state | Unknown without administrator rights (the query needs admin). Not expected to exist on Home. |
| Virtualization | A hypervisor is already running (HypervisorPresent = True). The firmware flag reads False because the hypervisor owns it. |
| RAM | 31.7 GB total, 15.6 GB free. 12 GB for a Sandbox is possible. |
| Disk | 90.9 GB free of 951.6 GB on C:. |
| Other VM tools | VirtualBox, VMware, Multipass, standalone QEMU: none found. WSL (Ubuntu, docker-desktop) is present, but those are Linux and cannot test a Windows installer. |

## What was created and verified

- `C:\IRIS-Test\` with `artifacts` (read-only to the guest), `scripts` (read-only), `results` (the only writable mapping).
- `C:\IRIS-Test\IRIS-Test.wsb`: vGPU disabled (CPU only), 12288 MB, networking on, audio, video, clipboard and printer redirection off, protected client on. No user profile, credential folder or existing Iris data is mapped.
- Beta 1 installer downloaded from the published release `v2.0.0-beta.1` and checked against the published `SHA256SUMS.txt`. **Result: match** (3,763,163 bytes; SHA-256 `e2b48e94...5617` equals the manifest line for `Iris_2.0.0_x64-setup.exe`). The installer was not executed on the host.
- Scripts (all parse cleanly; the in-guest ones have **never been run**):
  `scripts/testing/windows-sandbox.ps1` (preflight, prepare, run), `clean-install-test.ps1`, `upgrade-test.ps1`.

## Test matrix

| Scenario | Status |
|---|---|
| Installer checksum against the manifest | Done on the host, passed |
| Windows installer in a clean Sandbox | **Blocked** (no Sandbox on Home) |
| First launch, setup wizard, Python setup, Ollama setup, CPU hardware detection, AI recommendation, model download, first local answer, Help Center, server start, restart, error recovery, uninstall, reinstall | **Not tested** (need a clean Windows) |
| Beta 2 candidate build in a separate clean session | **Not tested**; also not built for this purpose yet |
| Beta 1 to Beta 2 update | **Not tested** |
| Physical GPU acceleration, microphone quality, real-phone connectivity, restart persistence | **Not tested**; need real hardware or a persistent VM |

## What unblocks it (owner decision, nothing changed on the host)

Pick one:
1. Upgrade this PC to Windows 11 Pro (licence purchase, host change), then enable the Windows Sandbox feature and restart once.
2. Use a second Windows 10/11 Pro PC or a cloud Windows VM (paid, needs approval).
3. Install VirtualBox (a host install) and use a Windows evaluation ISO.

Once any of these exists, run `scripts/testing/windows-sandbox.ps1 -Prepare` then `-Run` (Sandbox), or copy `C:\IRIS-Test\artifacts` and the two test scripts into the VM and run `clean-install-test.ps1` there. The scripts record timings, screenshots and pass, fail or not-tested per step. They do not click through the setup wizard; that part needs UI automation or a person.

## Update 2026-12-11: VirtualBox VM instead (owner approved option 3)

- VirtualBox 7.2.22 installed on the host via winget (owner approved the admin prompt). Host change: this is the only one.
- Windows 11 Enterprise LTSC 2024 evaluation ISO (build 26100.1742, en-US, 90-day trial) downloaded from Microsoft's download host: 5,112,850,432 bytes, equals the server's Content-Length; SHA-256 67CEC586...5DA68 (recorded, not compared with Microsoft's page because that page could not be fetched from here).
- VM `IRIS-Clean-Win11`: 12 GB RAM, 4 CPUs, EFI, TPM 2.0, 60 GB disk, NAT networking, clipboard and drag-drop off, no shared folders. Files live in `C:\IRIS-Test\vm`.
- Windows unattended setup started. **Observation:** VirtualBox runs through the Windows hypervisor (no direct VT-x because Windows' virtualization platform is active on this PC), so the guest is very slow: about 25 minutes just to reach "Searching for disks". A full Iris install with Python, Ollama and a model download will be slow; timings from this VM are not representative of a real PC.

## Beta 1 clean-install run on AppVeyor (2026-12-11)

Evidence label: **hosted CI VM, CPU only, automated, unattended. Not a person at a keyboard.** Log: `docs/testing/evidence/appveyor-beta1-clean-install-log.txt`; script: `scripts/testing/appveyor-clean-install.yml`. Machine: Windows Server 2019 Datacenter (build 17763), 5.9 GB RAM, Hyper-V video, no Iris installed before. This is a fresh VM but not a bare Windows 11, so the results are a good install check and not a full match for a home PC. Build 55274049, project `rashiq-webdev/iris-local`.

| Step | Result | Time |
|---|---|---|
| Download published installer and manifest | pass | 0.5 s |
| SHA-256 equals the published manifest | pass (e2b48e94...5617) | 0.5 s |
| Authenticode signature | NotSigned (expected for Beta 1) | |
| Silent install | pass, exit 0, 228 files, 13.7 MB | 2.4 s |
| First launch | pass, window "Iris" open after 20 s | 20 s |
| Server answers on 8765 before any set-up | **fail** within 90 s. Expected: the server is only installed by the setup wizard, which needs a click-through | 99 s |
| App restart | pass, process alive | 15 s |
| Uninstall | pass, 0 files left in the install folder | 6 s |
| Reinstall | pass | 2 s |

Not tested here: setup wizard, automatic Python and Ollama set-up, hardware detection and AI recommendation, model download, first AI answer, offline Help Center, error recovery, update to Beta 2. The wizard needs UI automation inside the guest or a person; screenshots were not captured (no interactive desktop in the CI session). Physical GPU, microphone, real phone and restart persistence remain **Not tested**.

## Beta 1 set-up run on AppVeyor, part 2 (2026-12-11)

Evidence label: **hosted CI VM (Windows Server 2019, 1-2 vCPU Xeon, 5.9 GB RAM, no GPU), automated, unattended**. It runs the same `payload\scripts\install.ps1` the setup wizard calls, then uses the server's HTTP API. It does **not** click through the wizard screens. Logs: `docs/testing/evidence/appveyor-beta1-*.log`. Builds 55275011 to 55275123 (several earlier runs failed because of my own test-script mistakes: a certificate callback and a bad brace; those are not product results).

| Step (Beta 1 as published) | Result |
|---|---|
| install.ps1 without Ollama (Python 3.11.9 environment, server files, start-up task, server start) | pass, 118 to 147 s |
| Server answers | pass, **over plain HTTP on 127.0.0.1:8765**. HTTPS handshake fails. CLEAN_INSTALL_TEST.md says https: wrong for a fresh install |
| Desktop sign-in with the local token | pass |
| Hardware detection (CPU only) | pass: tier "lite", profile "eco", recommends qwen3.5:4b |
| Unknown model refused | refused with HTTP 400, but the message was **"Could not read catalog ...\server\config\model_catalog.json"** |
| Kill the server, start-up task restarts it | pass, back in 12 s |
| App restart keeps set-up | pass |
| Offline Help Center content bundled | only weak evidence: help-related files are present (help_kb.py and others); the Help Center was not opened or rendered offline |
| Uninstall (`uninstall.exe /S`) | **fail: the Iris-Server scheduled task is left behind**; app files removed, data kept |
| Reinstall | pass |
| install.ps1 with -Ollama | **fail: did not finish in 40 minutes**; the 1.95 GB Ollama download stalled the script, so the server never started in that run |
| Model download, first local AI answer | **Not tested** (blocked by the two defects above) |

### Defects found and fixed in the Beta 2 candidate (code only; not yet run in a clean VM)
1. **Catalogs missing from the installer payload** (config/model_catalog.json, community_catalog.json): model install cannot work on a clean install. Fixed in scripts/stage_payload.py, regression test added (fb89bf6).
2. **Ollama download about 7x too slow** because PowerShell 5.1 draws a progress bar (measured 37 MB vs 244 MB in 30 s on this PC). Fixed with `$ProgressPreference = 'SilentlyContinue'` in scripts/install.ps1 (1fec723).
3. **Uninstall left the Iris-Server task and server processes running.** New NSIS pre-uninstall hook stops Iris server processes and unregisters Iris's own tasks, keeping data, keys and hooks (1fec723). The installer compiles; the hook has not been run.
4. Documentation: a fresh install serves HTTP (not HTTPS) on 8765 locally.

The Beta 2 candidate installer (SHA-256 4FB43A7E...D84DAE, built from fb89bf6 plus the 1fec723 changes, unsigned) exists only on this PC. It could not be used on AppVeyor without publishing it, so the fixes are verified only after a local-VM run.

## Local VirtualBox VM: three attempts, none usable (2026-12-11)

Host: Windows 11 Home with the Windows hypervisor active, so VirtualBox runs on the Hyper-V backend, not directly on VT-x.
1. EFI, 4 CPUs, 12 GB, TPM 2.0, default paravirtualization: Windows Setup ran but crawled (25 min to reach disk selection) and **hung at 53% for over 40 minutes** with the guest burning about 4 cores and no disk writes.
2. BIOS, 2 CPUs, 8 GB, no TPM: reached disk selection in 4 minutes, then Setup refused the unattended partition ("error selecting this partition").
3. EFI, 2 CPUs, 8 GB, paravirtualization off: froze in the firmware (no display after 3 minutes).
All three VMs were deleted; the Windows evaluation ISO is kept in C:\IRIS-Test\vm. **Result: the Windows 11 desktop walkthrough (wizard clicks, Beta 2 install and update, uninstall hook) is not tested.** A real second PC, a cloud Windows VM, or turning the Windows hypervisor off (host change, needs a restart and approval) would remove the blocker.

## Beta 2 candidate on AppVeyor (2026-12-11/12)

Evidence label: **hosted-CI-VM** (AppVeyor, Windows Server 2019, Xeon E5-2697 v3, 5.9 GB RAM, no GPU). Candidate = unsigned desktop installer
built from the local branch, delivered through a temporary secret gist (hash-checked in the VM, gists deleted afterwards). Logs:
`docs/testing/evidence/appveyor-beta2-full-run-{1,2,3}.log`.

| Run | Candidate | Result |
|---|---|---|
| 1 | with install.ps1 fixes (34b30e8) | install, set-up, uninstall, reinstall, Beta 1 → Beta 2 server update, timed Ollama step (371 s) all pass. **Model download failed**: "The local model server isn't answering" |
| 2 | + listener fix (c93fbf8) | model download passes (qwen3.5:4b, 147 s). First answer failed: my test script skipped the "select model" step the wizard performs (test-script gap, not a product defect) |
| 3 | same candidate, script selects the model | **All steps pass**, no failures |

Run 3 (final) timings: Beta 2 silent install 6 s; server set-up 110 s; sign-in + recommendation `tier=lite model=qwen3.5:4b profile=eco`;
kill → start-up task restores server in 7 s; app restart keeps server; uninstall removes app, task and server processes and keeps data;
Beta 1 → Beta 2 install over the top, "server outdated" detected, update step brings the server BUILD to the shipped one with the catalogs present and data kept (10 s);
`install.ps1 -Ollama` 276 s (installer download 90 s, silent installer 181 s); model download 85 s; **first local answer "ready" from qwen3.5:4b on CPU took 335 s** (cold model load on 2 vCPUs, no GPU).

Defect found in run 1 and fixed: nothing started Iris's own Ollama listener (port 11436) after Ollama was installed, and a server started from the Task Scheduler could not
find `ollama.exe` (stale PATH). Fix: `ollama_runtime.command()` also looks in `%LOCALAPPDATA%\Programs\Ollama`, and the first download starts the listener
(`tools_misc.start_pull`). Two regression tests added.

Caveats, stated plainly:
- A6 "unknown model refused" passes with HTTP 409 in part A because Ollama is not installed there; it proves the catalog-missing error is gone, not the catalog check itself (that was HTTP 400 in the earlier run).
- 335 s to the first CPU answer is a real usability finding for no-GPU machines; the app should show progress / warn (open item).
- Not tested: clicking through the wizard on screen, offline Help Center rendering, GPU, microphone, real-phone connectivity, restart persistence across a reboot.

## Published Beta 2 on AppVeyor (2026-12-23): the server does not start

Evidence label: **hosted CI VM (Windows Server 2019, no GPU), automated**. Build 55333947, log in `docs/testing/evidence/appveyor-beta2-published-2026-12-23.txt`,
script `scripts/testing/appveyor-beta2-published.yml`. The installer, uninstall, reinstall and Ollama set-up work. The Iris server never answers, after a
clean install and after updating from Beta 1, so sign-in, model download and chat were not reached.

Cause: `scripts/stage_payload.py` did not pack `jarvis_core/agent/` (needed at start) or `jarvis_core/desktop_platform/` (needed by three PC tools). Reproduced
from the Beta 2 source: `ModuleNotFoundError: No module named 'jarvis_core.agent'`. With both folders packed, all 217 modules import and the app builds in a
clean environment. A test now fails when staged code imports a file that is not staged, and the release build imports the staged copy before packing it.
**Not yet done:** a clean-VM run of an installer that contains the fix.

## Beta 3 on AppVeyor (2026-12-24): every step passes

Evidence label: **hosted CI VM (Windows Server 2019, no GPU), automated**. Build 55336697, log in `docs/testing/evidence/appveyor-beta3-2026-12-24.txt`.
A first candidate (build 55336634) installed and answered, but showed two older defects, both fixed before the final run: updates blocked by a running
Ollama, and "failed: timed out" during model verification. Not covered: Windows 11, the set-up screens, voice, GPU, phone pairing.
