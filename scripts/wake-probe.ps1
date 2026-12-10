# Wake-on-Wi-Fi feasibility test (not part of Jarvis yet): lets the PC's Wi-Fi adapter wake the PC from sleep, so a magic packet
# from a phone on the same Wi-Fi can be tried. Run from a normal PowerShell; it asks for administrator approval once.
#   .\wake-probe.ps1          arm the adapter (Windows: "Allow this device to wake the computer") and show what to test
#   .\wake-probe.ps1 -Undo    put it back
# It changes ONE setting (which device may wake the PC), nothing else, and writes every step to C:\Users\Public\jarvis-wake-probe.log.
# An adapter that is allowed to wake the PC keeps the Wi-Fi radio listening while asleep, so the battery drains a little faster.
param([switch]$Undo)
$ErrorActionPreference = "Stop"
$logFile = Join-Path $env:PUBLIC "jarvis-wake-probe.log"
function Note($text) { "$(Get-Date -Format HH:mm:ss) $text" | Add-Content -Path $logFile -Encoding utf8; Write-Host $text }
trap { Note "FAILED: $($_.Exception.Message) (line $($_.InvocationInfo.ScriptLineNumber))"; Read-Host "Press Enter to close"; break }
Note "start (Undo=$Undo, user=$env:USERNAME)"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    $arguments = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"")
    if ($Undo) { $arguments += "-Undo" }
    Start-Process powershell.exe -Verb RunAs -ArgumentList $arguments
    return
}

# The physical Wi-Fi adapter that is up.
$adapter = Get-NetAdapter -Physical | Where-Object { $_.Status -eq "Up" -and $_.PhysicalMediaType -match "802\.11|Native" } | Select-Object -First 1
if (-not $adapter) { throw "No Wi-Fi adapter is connected." }
$device = $adapter.InterfaceDescription
Note "adapter: $device"

function Armed { (powercfg /devicequery wake_armed 2>&1) -contains $device }
function Seconds($guid, $which) {
    $text = powercfg /query SCHEME_CURRENT SUB_SLEEP $guid 2>&1 | Out-String
    $m = [regex]::Match($text, "Current $which Power Setting Index: 0x([0-9a-fA-F]+)")
    if ($m.Success) { [Convert]::ToInt64($m.Groups[1].Value, 16) } else { -1 }
}
function Minutes($seconds) { if ($seconds -lt 0) { "unknown" } elseif ($seconds -eq 0) { "never" } else { "$([math]::Round($seconds / 60)) min" } }

Note ("wake armed before: " + (Armed))
if ($Undo) {
    powercfg /devicedisablewake "$device" | Out-Null
    Note ("wake armed after undo: " + (Armed) + "  (False is what we want)")
    Read-Host "Done. Press Enter to close"
    return
}
if (-not ((powercfg /devicequery wake_programmable 2>&1) -contains $device)) { throw "The firmware does not let this adapter wake the PC." }
powercfg /deviceenablewake "$device" | Out-Null
$ok = Armed
Note ("wake armed after: $ok  (True is what we want)")

$props = Get-NetAdapterAdvancedProperty -Name $adapter.Name -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -match "Magic Packet|Pattern Match" }
foreach ($p in $props) { Note ("driver: " + $p.DisplayName + " = " + $p.DisplayValue) }

$ip = Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 | Select-Object -First 1
$mask = [uint32]([math]::Pow(2, 32) - [math]::Pow(2, 32 - $ip.PrefixLength))
$bytes = ([Net.IPAddress]$ip.IPAddress).GetAddressBytes(); [Array]::Reverse($bytes)
$addr = [BitConverter]::ToUInt32($bytes, 0)
$bcastBytes = [BitConverter]::GetBytes([uint32](($addr -band $mask) -bor (-bnot $mask -band 0xFFFFFFFFL)))
[Array]::Reverse($bcastBytes)
$broadcast = ([Net.IPAddress]$bcastBytes).ToString()
$mac = ($adapter.MacAddress -replace "-", ":")
Note "send the magic packet to: MAC $mac, broadcast $broadcast, UDP port 9 (or 7)"

$sleepBattery = Seconds "29f6c1db-86da-48c5-9fdb-f2b67b1f44da" "DC"; $sleepAc = Seconds "29f6c1db-86da-48c5-9fdb-f2b67b1f44da" "AC"
$hibBattery = Seconds "9d7815a6-7ee4-497e-8888-515a05f02364" "DC"; $hibAc = Seconds "9d7815a6-7ee4-497e-8888-515a05f02364" "AC"
Note ("Sleep after: charger " + (Minutes $sleepAc) + ", battery " + (Minutes $sleepBattery))
Note ("Hibernate after: charger " + (Minutes $hibAc) + ", battery " + (Minutes $hibBattery) + "  (a PC that has HIBERNATED cannot be woken over Wi-Fi; test within a few minutes of sleeping first)")
Write-Host ""
Write-Host "TEST: 1) unplug nothing yet: put the PC to sleep (Start > Power > Sleep) with the charger connected." -ForegroundColor Cyan
Write-Host "      2) From a phone on the SAME Wi-Fi, send a magic packet with any free Wake-on-LAN app using the values above." -ForegroundColor Cyan
Write-Host "      3) Repeat on battery, then again after the PC has been asleep for 30+ minutes. Tell Claude what happened." -ForegroundColor Cyan
Write-Host "Undo later with:  .\wake-probe.ps1 -Undo" -ForegroundColor Cyan
Read-Host "Press Enter to close"
