#Requires -RunAsAdministrator
<#
Locks down C:\ProgramData\JarvisShared (Jarvis 2.0 security milestones 2.1 + 2.2; findings H1, H2, H3).

Before: every local account could create files in JarvisShared (BUILTIN\Users had write/append). A planted module in
app\ or python\ would run in every account's helper, in the Codex hook, and as SYSTEM (setup-unlock copies python\).
Any account could also write approval decisions, and the single helper token was readable by all.

After:
  JarvisShared, app\, python\, downloads\  SYSTEM + Administrators + the Jarvis account: full; other accounts: read/run
  approvals\<account>\, logs\<account>\    that account: modify; the Jarvis account: full; nobody else
  tokens\<account>.token                   that account: read; the Jarvis account: full; a new random secret each
  agent.token (the old shared token)       deleted

Run once at the PC, elevated:  powershell -ExecutionPolicy Bypass -File scripts\secure-shared.ps1
Re-running is safe. -Accounts defaults to every enabled local account; -Owner to the account that runs Jarvis.
#>
param(
    [string]$Owner = $env:USERNAME,
    # People's accounts only: Codex's sandbox accounts never run a Jarvis helper or hook.
    [string[]]$Accounts = @(Get-LocalUser | Where-Object { $_.Enabled -and $_.Name -notlike 'CodexSandbox*' } |
        ForEach-Object Name)
)
$ErrorActionPreference = 'Stop'
$shared = Join-Path $env:ProgramData 'JarvisShared'
$log = Join-Path $env:ProgramData 'JarvisShared-secure.log'
function Write-Log($text) { "$(Get-Date -Format s) $text" | Tee-Object -FilePath $log -Append }

if (-not (Get-LocalUser -Name $Owner -ErrorAction SilentlyContinue)) { throw "No local account named $Owner." }
if ($Accounts -notcontains $Owner) { $Accounts += $Owner }
Write-Log "securing $shared for owner $Owner, accounts: $($Accounts -join ', ')"
New-Item -ItemType Directory -Force $shared | Out-Null

# Take the tree back (some files were created by other accounts), then set one clean ACL that children inherit.
& takeown.exe /F $shared /R /D Y /A | Out-Null
& icacls.exe $shared /reset /T /C /Q | Out-Null
& icacls.exe $shared /inheritance:r /grant:r `
    '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "${Owner}:(OI)(CI)F" '*S-1-5-32-545:(OI)(CI)RX' /Q | Out-Null
& icacls.exe $shared /setowner $Owner /T /C /Q | Out-Null

# Per-account folders: only that account (and the Jarvis account) can write there.
foreach ($sub in 'approvals', 'logs', 'tokens') { New-Item -ItemType Directory -Force (Join-Path $shared $sub) | Out-Null }
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
foreach ($account in $Accounts) {
    foreach ($sub in 'approvals', 'logs') {
        $folder = Join-Path $shared "$sub\$account"
        New-Item -ItemType Directory -Force $folder | Out-Null
        & icacls.exe $folder /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' `
            "${Owner}:(OI)(CI)F" "${account}:(OI)(CI)M" /Q | Out-Null
    }
    # A fresh secret per account: its helper signs requests with it, the server signs replies with it.
    $bytes = New-Object byte[] 32
    $rng.GetBytes($bytes)
    $token = Join-Path $shared "tokens\$account.token"
    $new = "$token.new"
    New-Item -ItemType File -Force $new | Out-Null
    & icacls.exe $new /inheritance:r /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' "${Owner}:F" "${account}:R" /Q | Out-Null
    [IO.File]::WriteAllText($new, [Convert]::ToBase64String($bytes))  # the ACL is set before the secret is written
    Move-Item -Force $new $token
    Write-Log "account ${account}: approvals, logs and token ready"
}
# Old layout: the token every account could read, and approval files outside the per-account folders.
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $shared 'agent.token')
Get-ChildItem (Join-Path $shared 'approvals') -File -ErrorAction SilentlyContinue | Remove-Item -Force

# Check: no account other than SYSTEM / Administrators / the owner may write anywhere outside its own folders.
$problems = @()
foreach ($item in @(Get-Item $shared) + @(Get-ChildItem $shared -Recurse -Force)) {
    $relative = $item.FullName.Substring($shared.Length).TrimStart('\')
    $own = if ($relative -match '^(approvals|logs)\\([^\\]+)') { $Matches[2] }
           elseif ($relative -match '^tokens\\(.+)\.token$') { '' } else { '' }
    foreach ($rule in (Get-Acl $item.FullName).Access) {
        $name = $rule.IdentityReference.Value
        if ($rule.AccessControlType -ne 'Allow') { continue }
        if ($name -match '^(NT AUTHORITY\\SYSTEM|BUILTIN\\Administrators)$' -or $name -like "*\$Owner") { continue }
        $writes = ($rule.FileSystemRights -band ([Security.AccessControl.FileSystemRights]'Write, AppendData, Delete, ChangePermissions, TakeOwnership')) -ne 0
        if ($writes -and -not ($own -and $name -like "*\$own")) { $problems += "$relative : $name $($rule.FileSystemRights)" }
    }
}
if ($problems) { Write-Log "PROBLEMS:`n$($problems -join "`n")"; exit 1 }
Write-Log 'OK: only the owner, SYSTEM and Administrators can write outside each account''s own folders'
