# P1c sandbox findings (desktop data location, installer upgrade, live tool count)

Status: research only. No source code, installed app, server, phone or owner data was changed or read.
Base: branch `iris-p0`. Method: read the Tauri 2.12.7 and wry 0.57.4 sources, the repo `tauri.conf.json`, and a
generated NSIS script from an earlier release build (`installer.nsi`, x64, same config). Directory NAMES only were listed
under `%LOCALAPPDATA%` on the dev machine; no file contents there were read. No installer was executed.

## 1. Where the desktop app keeps WebView2 data (and onboarding flags)

Chain, with source evidence:

1. `tauri.conf.json` has `"identifier": "local.jarvis.desktop"` and `"productName": "Jarvis"`.
2. Tauri `manager/webview.rs`: on Windows and Linux, if no `data_directory` is set on the webview, it is forced to
   `app_local_data_dir()` ("in `windows`, we need to force a data_directory").
3. Tauri `path/desktop.rs`: `app_local_data_dir()` = `dirs::data_local_dir()` joined with `config().identifier`
   (docs: "Resolves to local_data_dir/${bundle_identifier} ... On Windows and Linux this is also the default data
   directory of the webviews").
4. The WebView2 user-data folder is therefore `%LOCALAPPDATA%\<identifier>\EBWebView`. `localStorage` lives inside that
   profile (Chromium profile storage, keyed by web origin, not by product name).
5. Dev machine check (names only): `%LOCALAPPDATA%` contains a folder named exactly `local.jarvis.desktop` with a single
   child `EBWebView`. The install folder is a separate `%LOCALAPPDATA%\Jarvis` (contains the exe, `payload`,
   `uninstall.exe`). So the profile folder follows the identifier; the install folder follows `productName`.

Conclusions:

- Changing `productName` does NOT move or lose WebView data (it is not part of the path). Window titles are also not
  part of it.
- Changing `identifier` DOES lose it: a new folder `%LOCALAPPDATA%\<new identifier>\EBWebView` is created empty, so the
  `jarvis.onboarding.model-step` and `jarvis.onboarding.live-step` flags (and the other 6 `jarvis.*` keys) reset and
  onboarding re-shows. The old folder is left orphaned.
- The identifier also feeds the installer: `MANUFACTURER` in the generated script is `jarvis` (observed for identifier
  `local.jarvis.desktop`), and the install-location registry key is `Software\<MANUFACTURER>\<productName>`; the
  template's "delete app data" option removes `%APPDATA%\<identifier>` and `%LOCALAPPDATA%\<identifier>`. Which identifier
  segment becomes the manufacturer is inferred from this one sample, not read from the bundler source.
- Recommendation unchanged: keep `identifier`. Keep the `COMPAT` guard test.
- The server-side copy of the flags (migration step M1) remains the safety net, but is only needed if the identifier is
  ever changed.

Not verified (would need running the app): the exact Chromium sub-path (`EBWebView\Default\Local Storage\leveldb`) and
that the production origin string does not change with the rebrand (it should not: it comes from Tauri's custom
protocol, not the product name).

## 2. NSIS behaviour on upgrade (from the generated `installer.nsi`)

Values derived from `productName` (`PRODUCTNAME`): uninstall registry key
`HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\<productName>` (`UNINSTKEY`, currentUser mode), the install
registry key `Software\<manufacturer>\<productName>`, default install dir `%LOCALAPPDATA%\<productName>` (currentUser),
Start menu shortcut `<productName>.lnk`, desktop shortcut `<productName>.lnk`, the autostart `Run` value name used by the
uninstaller (`<productName>`), and the "app is running" check text. The executable name is NOT from `productName` here:
`MAINBINARYNAME` is `jarvis-desktop` (the Cargo package name), unchanged by a `productName` change.

Same `productName` (normal upgrade):

- The installer finds `UNINSTKEY`, compares versions, and (in the interactive path) offers upgrade; passive and update
  modes proceed automatically. It runs the old `uninstall.exe` with `/UPDATE` (plus `/P` if passive) and `_?=<old
  install dir>`, then installs into the same directory restored from the install registry key
  (`RestorePreviousInstallLocation`). Update mode skips deleting the autostart value and skips the delete-app-data path.
- Shortcuts are updated in place (retargeted if the main binary name changed); the single Add/Remove entry is rewritten.
- The WebView profile folder is untouched.

Changed `productName` (what a rename would do):

- `UNINSTKEY` lookup finds nothing, so the installer does not uninstall the old version. It installs a second copy into
  `%LOCALAPPDATA%\<new name>` with a new uninstall entry and new shortcut files. The old install, its Start menu and
  desktop shortcuts, its Add/Remove entry and its autostart value remain, so the user has two apps.
- The new copy and the old one both open the same WebView profile (identifier unchanged), so running both at once could
  contend for it. The data folder (`OpenJarvisLocal`) is shared as well.
- `CheckIfAppIsRunning` looks for the exe name, which is unchanged, so a running old copy would be detected by the new
  installer only if it resolves the same exe path; do not rely on it.
- Autostart: the uninstaller removes a `Run` value named after `productName`; the autostart plugin's own value name was
  not checked in the plugin source here, so assume a rename could orphan or duplicate it (inference).

Conclusion: keep `productName` for this rebrand. A real installed-product rename needs an NSIS pre-install hook
(`installer-hooks.nsh`) that reads the old `UNINSTKEY`, runs the old uninstaller silently with `/UPDATE`, moves the
shortcuts and autostart value, and a sandboxed install test. A silent install into a throwaway directory was not run
in this task; it was not needed to answer the question and the machine's real install uses the same install registry
keys, so an unredirected test would have touched it.

## 3. Live tool count (runtime)

Method: `scripts/count_tools.py` sets a throwaway `LOCALAPPDATA` (so no real user data or MCP approvals are read),
imports `jarvis_core.runtime`, calls `all_tools()` (the function the agent uses) and counts `ToolDef` objects.

- Total registered: **120** (all built-in; names unique). MCP-dynamic tools: **0** in a clean profile (they only exist
  after the user approves an MCP server, so the number is user-dependent and excluded).
- Security Lab fixtures: 4 `ToolDef`s in `security_lab.py` (`read_note`, `send_message`, `delete_all_files`, `open_app`),
  built separately for the lab and not part of `all_tools()`; they are not in the 120.
- Older notes say "81 tools"; the 120 figure is the current runtime count and should replace it in docs.

By first (primary) group, which sums to 120: android 19, files 15, desktop 14, dev 10, system 10, browser 8, connect 6,
memory 6, web 6, claude 5, tasks 5, prompt 4, comms 3, models 2, skills 2, general 1, research 1, shell 1, vision 1,
writing 1.

Membership counts (a tool can belong to several groups, so these do not sum to 120): android 19, browser 10, calls 4,
claude 5, claude_public 1, code 4, comms 9, connect 6, desktop 14, dev 17, files 17, general 1, media 2, memory 6,
models 3, prompt 4, research 1, shell 2, skills 2, system 11, tasks 5, vision 5, web 7, writing 2.

Reproduce: run `python -I scripts/count_tools.py` with the project's Python.
