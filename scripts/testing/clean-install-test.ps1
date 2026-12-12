<#
Runs INSIDE Windows Sandbox (refuses to run on a PC that already has Iris). Silent-installs the mapped installer,
launches it, records timings, screenshots and log lines to C:\iris\results. Steps that need a person or a persistent VM
are recorded as "not tested", never as passed.
#>
param([string]$Installer = 'C:\iris\artifacts\Iris_2.0.0_x64-setup.exe', [string]$Out = 'C:\iris\results')
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force $Out | Out-Null
$results = [System.Collections.Generic.List[object]]::new()
function Step($name, [scriptblock]$body) {
  $sw = [Diagnostics.Stopwatch]::StartNew(); $status = 'pass'; $detail = ''
  try { $detail = & $body } catch { $status = 'fail'; $detail = $_.Exception.Message }
  $results.Add([pscustomobject]@{ step = $name; status = $status; seconds = [math]::Round($sw.Elapsed.TotalSeconds,1); detail = "$detail" })
  $results | ConvertTo-Json -Depth 4 | Set-Content "$Out\clean-install-result.json" -Encoding utf8
}
function Shot($n) {
  Add-Type -AssemblyName System.Windows.Forms,System.Drawing
  $b = [Windows.Forms.SystemInformation]::VirtualScreen; $bmp = New-Object Drawing.Bitmap $b.Width,$b.Height
  [Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Location,[Drawing.Point]::Empty,$b.Size); $bmp.Save("$Out\$n.png")
}
$installDir = "$env:LOCALAPPDATA\Iris"
Step 'precondition: sandbox is clean (no Iris installed)' { if (Test-Path $installDir) { throw 'Iris already present - refusing to continue' } 'clean' }
Step 'installer present and signature info' { $s = Get-AuthenticodeSignature $Installer; "sha256=$((Get-FileHash $Installer).Hash) signature=$($s.Status)" }
Step 'silent install' { $p = Start-Process $Installer '/S' -PassThru -Wait; if ($p.ExitCode -ne 0) { throw "exit $($p.ExitCode)" }; if (-not (Test-Path "$installDir\iris-desktop.exe")) { throw 'iris-desktop.exe missing' }; "installed, exit 0" }
Step 'first launch' { $p = Start-Process "$installDir\iris-desktop.exe" -PassThru; Start-Sleep 20; Shot 'first-launch'; if ($p.HasExited) { throw "exited $($p.ExitCode)" }; "running pid $($p.Id)" }
Step 'cpu-only: no NVIDIA adapter visible' { $g = (Get-CimInstance Win32_VideoController | Select -Expand Name) -join '; '; "adapters: $g (GPU acceleration NOT tested here)" }
Step 'server health after setup (waits up to 15 min for Python + env)' {
  $end = (Get-Date).AddMinutes(15); $ok = $false
  while ((Get-Date) -lt $end -and -not $ok) { try { [Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }; $r = Invoke-WebRequest https://127.0.0.1:8765/health -UseBasicParsing -TimeoutSec 5; $ok = ($r.StatusCode -eq 200) } catch { Start-Sleep 15 } }
  Shot 'after-setup'; if (-not $ok) { throw 'server never answered (setup wizard likely needs a person to click through)' }; 'server answered'
}
Step 'restart app' { Get-Process iris-desktop -EA SilentlyContinue | Stop-Process -Force; Start-Sleep 3; $p = Start-Process "$installDir\iris-desktop.exe" -PassThru; Start-Sleep 15; Shot 'after-restart'; "pid $($p.Id) alive=$(-not $p.HasExited)" }
Step 'uninstall' { Get-Process iris-desktop -EA SilentlyContinue | Stop-Process -Force; $u = Get-ChildItem $installDir -Filter 'uninstall*.exe' | Select -First 1; if (-not $u) { throw 'no uninstaller found' }; Start-Process $u.FullName '/S' -Wait; Start-Sleep 5; if (Test-Path "$installDir\iris-desktop.exe") { throw 'binary still present' }; 'binary removed' }
Step 'reinstall' { Start-Process $Installer '/S' -Wait; if (-not (Test-Path "$installDir\iris-desktop.exe")) { throw 'missing after reinstall' }; 'ok' }
$results | Format-Table -AutoSize | Out-String | Set-Content "$Out\clean-install-summary.txt"
'NOT TESTED by this script: model download + first AI answer, Ollama install, Help Center, error recovery, wizard clicks (need UI automation or a person).' | Add-Content "$Out\clean-install-summary.txt"
