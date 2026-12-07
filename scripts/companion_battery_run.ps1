<#
Companion battery A/B sampler for a phone that is NOT charging (wireless adb), for the 24 h unplugged run described in
docs/companion/BATTERY_BENCHMARKS.md section 7. It only READS counters; it changes nothing on the phone.

Usage (one phone attached; pass -Serial when several are):
  .\scripts\companion_battery_run.ps1 -Label companion-on  -Hours 24 -IntervalMinutes 30
  .\scripts\companion_battery_run.ps1 -Label companion-off -Hours 24 -IntervalMinutes 30
Run the two labels on two different days with the same Wi-Fi, same apps and a similar usage pattern, then compare the
CSV files. Output: companion-battery-<label>.csv in -OutDir (default: current folder).

Before the first sample: adb shell dumpsys batterystats --reset ; unplug the cable (wireless adb: adb pair / adb connect).
A sample while the phone is charging is flagged charging=1 and must be ignored.
#>
param(
    [string]$Serial = "",
    [Parameter(Mandatory = $true)][string]$Label,
    [double]$Hours = 24,
    [int]$IntervalMinutes = 30,
    [string]$OutDir = "."
)
$package = "com.jarvis.local"
function Adb { if ($Serial) { & adb -s $Serial @args } else { & adb @args } }
$csv = Join-Path $OutDir "companion-battery-$Label.csv"
"time,battery_pct,charging,screen_on,cpu_pct_main,cpu_pct_listener,pss_kb_total,wakelock_lines,wakeups_jobs,standby_bucket" | Set-Content $csv
$end = (Get-Date).AddHours($Hours)
while ((Get-Date) -lt $end) {
    $bat = (Adb shell dumpsys battery) -join "`n"
    $pct = [regex]::Match($bat, "level: (\d+)").Groups[1].Value
    $ac = [regex]::Match($bat, "(AC|USB|Wireless) powered: true").Success
    $screen = ((Adb shell dumpsys power) -join "`n") -match "mWakefulness=Awake"
    $top = (Adb shell top -b -n 1 -m 40) -join "`n"
    function Cpu($proc) { $m = [regex]::Match($top, "(?m)^\s*\d+\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+\S+\s+([\d.]+)\s+\S+\s+\S+\s+$([regex]::Escape($proc))\s*$"); if ($m.Success) { $m.Groups[1].Value } else { "" } }
    $meminfo = (Adb shell dumpsys meminfo $package) -join "`n"
    $pss = [regex]::Match($meminfo, "TOTAL PSS:\s+(\d+)").Groups[1].Value
    if (-not $pss) { $pss = [regex]::Match($meminfo, "TOTAL\s+(\d+)").Groups[1].Value }
    $wl = ((Adb shell dumpsys power) -join "`n" | Select-String -Pattern $package -AllMatches).Matches.Count
    $jobs = ((Adb shell dumpsys jobscheduler $package) -join "`n" | Select-String -Pattern "JOB #" -AllMatches).Matches.Count
    $bucket = (Adb shell am get-standby-bucket $package) -join ""
    "{0},{1},{2},{3},{4},{5},{6},{7},{8},{9}" -f (Get-Date -Format s), $pct, [int]$ac, [int]$screen, (Cpu $package), (Cpu "$package`:listener"), $pss, $wl, $jobs, $bucket | Add-Content $csv
    Start-Sleep -Seconds ($IntervalMinutes * 60)
}
# End of run: keep the system's own per-app estimate and wake-up/job accounting next to the CSV.
Adb shell dumpsys batterystats $package | Set-Content (Join-Path $OutDir "companion-batterystats-$Label.txt")
Adb shell dumpsys activity exit-info $package | Set-Content (Join-Path $OutDir "companion-exitinfo-$Label.txt")
Write-Host "Done. Compare battery_pct over time between the on and off runs; see BATTERY_BENCHMARKS.md section 7."
