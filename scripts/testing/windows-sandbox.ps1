<#
Windows Sandbox harness for Iris clean-install tests.
  -Preflight   check edition, feature, RAM, disk, CLI (read-only, changes nothing)
  -Prepare     create C:\IRIS-Test, download + verify the published installer, write IRIS-Test.wsb
  -Run         start the sandbox with that config (only if the preflight passes)
Host safety: no private folder, credential or existing Iris install is mapped. Artifacts are mapped read-only;
only C:\IRIS-Test\results is writable, and it holds sanitized output only.
#>
param(
  [switch]$Preflight, [switch]$Prepare, [switch]$Run,
  [string]$Root = 'C:\IRIS-Test',
  [string]$Tag = 'v2.0.0-beta.1',
  [string]$Installer = 'Iris_2.0.0_x64-setup.exe',
  [int]$MemoryMB = 12288,
  [string]$Scenario = 'clean-install'   # clean-install | upgrade
)
$ErrorActionPreference = 'Stop'

function Get-SandboxState {
  $os = Get-CimInstance Win32_OperatingSystem
  $cs = Get-CimInstance Win32_ComputerSystem
  $disk = Get-PSDrive -Name ($Root.Substring(0,1))
  $exe = Test-Path "$env:WINDIR\System32\WindowsSandbox.exe"
  $wsb = Test-Path "$env:WINDIR\System32\wsb.exe"
  $feature = 'unknown (needs admin)'
  try { $feature = (Get-WindowsOptionalFeature -Online -FeatureName 'Containers-DisposableClientVM' -ErrorAction Stop).State } catch {}
  [pscustomobject]@{
    Edition = $os.Caption; Build = $os.BuildNumber
    RamTotalGB = [math]::Round($os.TotalVisibleMemorySize/1MB,1); RamFreeGB = [math]::Round($os.FreePhysicalMemory/1MB,1)
    DiskFreeGB = [math]::Round($disk.Free/1GB,1); HypervisorPresent = $cs.HypervisorPresent
    SandboxExe = $exe; WsbCli = $wsb; SandboxFeature = "$feature"
    Usable = ($exe -and $os.Caption -notmatch 'Home')
  }
}

if ($Preflight -or (-not $Prepare -and -not $Run)) {
  $s = Get-SandboxState; $s | Format-List
  if (-not $s.Usable) { Write-Host 'BLOCKED: Windows Sandbox is not available on this PC (Home edition or feature missing).' -ForegroundColor Yellow; exit 2 }
  exit 0
}

if ($Prepare) {
  New-Item -ItemType Directory -Force "$Root\artifacts","$Root\results","$Root\scripts" | Out-Null
  $base = "https://github.com/rashiq-webdev/iris-local/releases/download/$Tag"
  foreach ($f in 'SHA256SUMS.txt', $Installer) { Invoke-WebRequest "$base/$f" -OutFile "$Root\artifacts\$f" }
  $want = ((Get-Content "$Root\artifacts\SHA256SUMS.txt") | Where-Object { $_ -match [regex]::Escape($Installer) }) -split '\s+' | Select-Object -First 1
  $got = (Get-FileHash "$Root\artifacts\$Installer" -Algorithm SHA256).Hash
  if ($want -ine $got) { throw "SHA-256 mismatch for $Installer (published $want, got $got)" }
  Write-Host "SHA-256 verified: $got"
  Copy-Item "$PSScriptRoot\clean-install-test.ps1","$PSScriptRoot\upgrade-test.ps1" "$Root\scripts" -Force
  $cmd = if ($Scenario -eq 'upgrade') { 'upgrade-test.ps1' } else { 'clean-install-test.ps1' }
  @"
<Configuration>
  <VGpu>Disable</VGpu>
  <Networking>Enable</Networking>
  <MemoryInMB>$MemoryMB</MemoryInMB>
  <AudioInput>Disable</AudioInput>
  <VideoInput>Disable</VideoInput>
  <ClipboardRedirection>Disable</ClipboardRedirection>
  <PrinterRedirection>Disable</PrinterRedirection>
  <ProtectedClient>Enable</ProtectedClient>
  <MappedFolders>
    <MappedFolder><HostFolder>$Root\artifacts</HostFolder><SandboxFolder>C:\iris\artifacts</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$Root\scripts</HostFolder><SandboxFolder>C:\iris\scripts</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>$Root\results</HostFolder><SandboxFolder>C:\iris\results</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder>
  </MappedFolders>
  <LogonCommand><Command>powershell -ExecutionPolicy Bypass -File C:\iris\scripts\$cmd</Command></LogonCommand>
</Configuration>
"@ | Set-Content "$Root\IRIS-Test.wsb" -Encoding utf8
  Write-Host "Wrote $Root\IRIS-Test.wsb (CPU only: vGPU disabled, ${MemoryMB} MB RAM, network on, artifacts read-only)"
}

if ($Run) {
  $s = Get-SandboxState
  if (-not $s.Usable) { Write-Host 'BLOCKED: Windows Sandbox unavailable; nothing started.' -ForegroundColor Yellow; exit 2 }
  Start-Process "$env:WINDIR\System32\WindowsSandbox.exe" -ArgumentList "$Root\IRIS-Test.wsb"
}
