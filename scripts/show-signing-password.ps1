# Shows the Android release key's password once, so you can save it in your password manager (launch brief D4).
# Run it yourself in your own terminal; nothing else prints it. Keep it with a backup of the key file
# (its place is printed below): losing either means existing users can never get app updates.
#
#   .\scripts\show-signing-password.ps1
$ErrorActionPreference = 'Stop'
$python = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\venv\Scripts\python.exe'
$repo = Split-Path -Parent $PSScriptRoot
$code = "import sys; sys.path.insert(0, r'$repo'); from jarvis_core import secret_store; print(secret_store.get_secret('android-signing') or '')"
$password = & $python -c $code
if (-not $password) { throw 'No Android signing password is stored (python scripts\android_signing.py create).' }
$key = & $python -c "import sys; sys.path.insert(0, r'$PSScriptRoot'); import android_signing as a; print(a.KEYSTORE, '(alias ' + a.ALIAS + ')')"  # one place names it
Write-Host "Key file: $key"
Write-Host "Password: $password"
Write-Host 'Save both in your password manager now, then clear this window (cls).'
