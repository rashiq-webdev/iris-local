; Iris installer hooks (Tauri NSIS "installerHooks").
;
; 1. Rename migration (2026-12-07): the app used to be installed as "Jarvis" (productName Jarvis, jarvis-desktop.exe,
;    %LOCALAPPDATA%\Jarvis). The Tauri template keys the install on productName, so an "Iris" installer would otherwise
;    leave the old install next to the new one. PREINSTALL silently runs the old uninstaller (no "delete app data": the
;    bundle identifier local.jarvis.desktop and %LOCALAPPDATA%\OpenJarvisLocal are never touched), moves the Start menu /
;    desktop shortcuts and the sign-in autostart entry to Iris, and removes what the old uninstaller leaves. It does nothing
;    when no old install exists, in every mode (interactive, /P, /UPDATE, /S).
; 2. The installer asks nothing after the files are copied: Iris Live (hands-free calls) is offered in the app's first run, in
;    its Voice step, and in Settings. `--setup-live` still opens that step.

Var IrisOldDir
Var IrisOldRun
Var IrisKeepDesktopLnk
Var IrisKeepStartLnk

!macro NSIS_HOOK_PREINSTALL
  StrCpy $IrisOldDir ""
  StrCpy $IrisOldRun ""
  StrCpy $IrisKeepDesktopLnk 0
  StrCpy $IrisKeepStartLnk 0

  ; Where the old install lives: the "Software\jarvis\Jarvis" default value (unquoted), else the Apps & features entry.
  ReadRegStr $IrisOldDir HKCU "Software\jarvis\Jarvis" ""
  ${If} $IrisOldDir == ""
    ReadRegStr $R3 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Jarvis" "InstallLocation"
    StrCpy $R4 $R3 1
    ${If} $R4 == '"'
      StrCpy $R3 $R3 -1 1
    ${EndIf}
    StrCpy $IrisOldDir $R3
  ${EndIf}

  ; The sign-in autostart value written by the old app (the autostart plugin names it after productName). Read it before
  ; the old uninstaller deletes it; Iris re-creates it below only when it pointed at the old app.
  ReadRegStr $R5 HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Jarvis"
  ${If} $R5 != ""
    ${StrLoc} $R6 $R5 "jarvis-desktop.exe" ">"
    ${If} $R6 != ""
      StrCpy $IrisOldRun $R5
    ${EndIf}
  ${EndIf}

  ${If} $IrisOldDir != ""
  ${AndIf} $IrisOldDir != $INSTDIR
    ; Remember which shortcuts point at the old exe, so Iris gets them back even in /UPDATE or /NS mode.
    !insertmacro IsShortcutTarget "$DESKTOP\Jarvis.lnk" "$IrisOldDir\jarvis-desktop.exe"
    Pop $R6
    ${If} $R6 = 1
      StrCpy $IrisKeepDesktopLnk 1
    ${EndIf}
    !insertmacro IsShortcutTarget "$SMPROGRAMS\Jarvis.lnk" "$IrisOldDir\jarvis-desktop.exe"
    Pop $R6
    ${If} $R6 = 1
      StrCpy $IrisKeepStartLnk 1
    ${EndIf}

    ${If} ${FileExists} "$IrisOldDir\uninstall.exe"
      ; /S: silent, never ask. No /UPDATE: the old uninstaller removes its own shortcuts and Add/Remove entry. "Delete app
      ; data" is only ever set from its confirm page, which a silent run skips. _?= runs it in place and waits for it.
      ClearErrors
      ExecWait '"$IrisOldDir\uninstall.exe" /S _?=$IrisOldDir' $R7
      ${If} ${Errors}
      ${OrIf} $R7 <> 0
      ${OrIf} ${FileExists} "$IrisOldDir\jarvis-desktop.exe"
        Abort "The previous Jarvis install could not be removed (exit code $R7). Close Jarvis, then run the Iris installer again."
      ${EndIf}
    ${EndIf}

    ; Leftovers the in-place uninstaller cannot remove (itself, the resource folder, its registry traces).
    Delete "$IrisOldDir\uninstall.exe"
    RMDir /r "$IrisOldDir\payload"
    RMDir "$IrisOldDir"
    DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Jarvis"
    DeleteRegKey HKCU "Software\jarvis\Jarvis"
    DeleteRegKey /ifempty HKCU "Software\jarvis"
  ${EndIf}

  ; Stale hand-made or script-made launchers: rename them, keep their targets.
  ${If} ${FileExists} "$SMPROGRAMS\Jarvis HUD.lnk"
  ${AndIfNot} ${FileExists} "$SMPROGRAMS\Iris HUD.lnk"
    Rename "$SMPROGRAMS\Jarvis HUD.lnk" "$SMPROGRAMS\Iris HUD.lnk"
  ${EndIf}
  ${If} ${FileExists} "$SMPROGRAMS\Jarvis.lnk"   ; not the desktop app's (the old uninstaller removed that one): the HUD launcher
  ${AndIfNot} ${FileExists} "$SMPROGRAMS\Iris HUD.lnk"
    Rename "$SMPROGRAMS\Jarvis.lnk" "$SMPROGRAMS\Iris HUD.lnk"
  ${EndIf}
  ${If} ${FileExists} "$DESKTOP\Jarvis.lnk"
  ${AndIfNot} ${FileExists} "$DESKTOP\Iris HUD.lnk"
    Rename "$DESKTOP\Jarvis.lnk" "$DESKTOP\Iris HUD.lnk"
  ${EndIf}
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Jarvis"
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ; Keep the launchers the user had: Iris.lnk replaces Jarvis.lnk (same place, new name, AppUserModelId = bundle id).
  ${If} $IrisKeepStartLnk = 1
  ${AndIfNot} ${FileExists} "$SMPROGRAMS\${PRODUCTNAME}.lnk"
    CreateShortcut "$SMPROGRAMS\${PRODUCTNAME}.lnk" "$INSTDIR\${MAINBINARYNAME}.exe"
    !insertmacro SetLnkAppUserModelId "$SMPROGRAMS\${PRODUCTNAME}.lnk"
  ${EndIf}
  ${If} $IrisKeepDesktopLnk = 1
  ${AndIfNot} ${FileExists} "$DESKTOP\${PRODUCTNAME}.lnk"
    CreateShortcut "$DESKTOP\${PRODUCTNAME}.lnk" "$INSTDIR\${MAINBINARYNAME}.exe"
    !insertmacro SetLnkAppUserModelId "$DESKTOP\${PRODUCTNAME}.lnk"
  ${EndIf}
  ; Autostart at sign-in, exactly as before (same --minimized argument), under the new name the app itself now checks.
  ${If} $IrisOldRun != ""
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "${PRODUCTNAME}" '"$INSTDIR\${MAINBINARYNAME}.exe" --minimized'
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  ; Beta 2: a normal uninstall must not leave the server's start-up tasks or running processes behind (Beta 1 did).
  ; Stops only processes started from this user's Iris data folder and unregisters only Iris's own tasks. The data folder,
  ; API keys and Claude Code hooks are kept (the data folder keeps its pre-rename name, split here so the brand guard stays strict; scripts\uninstall.ps1 -Apply -RemoveData is the full clean-up).
  nsExec::Exec `powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "$$d=Join-Path $$env:LOCALAPPDATA ('OpenJarvis' + 'Local'); Get-CimInstance Win32_Process | Where-Object { ($$_.Name -eq 'python.exe' -or $$_.Name -eq 'pythonw.exe') -and $$_.CommandLine -like ('*' + $$d + '*') } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force -ErrorAction SilentlyContinue }; foreach ($$t in 'Iris-Server','Iris-LocalDashboard','Iris-BackgroundMonitor','Iris-CertRenew') { Unregister-ScheduledTask -TaskName $$t -Confirm:$$false -ErrorAction SilentlyContinue }"`
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
!macroend
