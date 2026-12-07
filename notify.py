"""Windows desktop notifications without third-party packages.

Uses the Windows Runtime toast API from Windows PowerShell 5.1, attributed to
the PowerShell app id so no registration or Administrator access is needed.
Falls back to a system beep if toasts are unavailable.
"""
import os
from pathlib import Path
import subprocess
import winsound
from xml.sax.saxutils import escape

from jarvis_core.branding import ASSISTANT_NAME

APP_ID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml([Console]::In.ReadToEnd())
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:JARVIS_TOAST_APP).Show($toast)
"""


def toast(title, message):
    payload = (f"<toast><visual><binding template='ToastGeneric'><text>{escape(title[:80])}</text>"
               f"<text>{escape(message[:300])}</text></binding></visual></toast>")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
                                input=payload, text=True, encoding="utf-8", capture_output=True, timeout=15,
                                env={**os.environ, "JARVIS_TOAST_APP": APP_ID},
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        delivered = result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        delivered = False
    winsound.MessageBeep()
    return delivered


if __name__ == "__main__":
    import sys

    print("delivered" if toast(ASSISTANT_NAME, " ".join(sys.argv[1:]) or "Notification test") else "fallback beep")
