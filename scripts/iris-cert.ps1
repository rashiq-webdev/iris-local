<#
 Iris certificate renewal helper (the private-VPN listener's Let's Encrypt certificate).
   .\scripts\iris-cert.ps1 status        days left, token stored or not, last renewal result
   .\scripts\iris-cert.ps1 store-token   asks for the DuckDNS token (hidden) and keeps it in Windows Credential Manager
   .\scripts\iris-cert.ps1 renew         renews when 30 days or fewer are left (add --force to renew now)
 The token is never printed, written to a file or put on a command line.
#>
$python = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal/venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Iris is not installed for this Windows user. Install it first.' }
Push-Location (Join-Path $PSScriptRoot '..')
try {
    & $python -m jarvis_core.cert_renew @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
