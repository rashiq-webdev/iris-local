; Jarvis installer hooks (Tauri NSIS "installerHooks").
;
; Jarvis Live (the LiveKit voice stack) is optional and is never bundled or downloaded by this installer. The finish
; page's two checkbox slots (run Jarvis, desktop shortcut) are already used by Tauri's template and cannot be
; extended from a hooks file, so the offer is a question after the files are installed. The default answer is No.
; A "Yes" only starts Jarvis Desktop with --setup-live, which opens the Jarvis Live setup in the app: the app shows
; what will be downloaded and its licences, asks for confirmation, and does the SHA-256-verified download itself.
; Silent (/S), passive (/P) and update (/UPDATE) installs never ask and never set it up.

!macro NSIS_HOOK_PREINSTALL
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ${If} $PassiveMode <> 1
  ${AndIf} $UpdateMode <> 1
  ${AndIfNot} ${Silent}
    MessageBox MB_YESNO|MB_DEFBUTTON2|MB_ICONQUESTION "Set up Jarvis Live (optional)?$\r$\n$\r$\nJarvis Live is hands-free voice calls with Jarvis. It needs a LiveKit server (about 20 MB) and some Python packages, downloaded from the internet. This installer downloads nothing: after you choose Yes, Jarvis opens a setup screen that shows exactly what is downloaded and the licences, and asks you to confirm. You can also do this later in Settings." /SD IDNO IDNO jarvis_live_skip
    nsis_tauri_utils::RunAsUser "$INSTDIR\${MAINBINARYNAME}.exe" "--setup-live"
    jarvis_live_skip:
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREUNINSTALL
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
!macroend
