<#
Builds the unsigned desktop installer (Beta 2 candidate) without npm/npx, for PCs where the npm wrapper fails
("Could not determine Node.js install directory"). Same steps as scripts/build-release.ps1 for the desktop part:
native video worker, staged payload, front end, tauri build. Nothing is signed or published.
Output: desktop\src-tauri\target\release\bundle\nsis\*.exe
#>
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\venv\Scripts\python.exe'
$flags = @('--preserve-symlinks', '--preserve-symlinks-main')
$env:RUSTFLAGS = "--remap-path-prefix=$env:USERPROFILE=~ --remap-path-prefix=$repo=jarvis"
$env:JARVIS_STAGE_NATIVE = '1'
function Run($what, [scriptblock]$cmd) {
  Write-Host "== $what"; $ErrorActionPreference = 'Continue'; & $cmd 2>&1 | ForEach-Object { "$_" }
  $code = $LASTEXITCODE; $ErrorActionPreference = 'Stop'; if ($code -ne 0) { throw "$what failed ($code)" }
}
try {
  Run 'native video worker' { cargo build --release --manifest-path "$repo\native\Cargo.toml" -p jarvis-video }
  Push-Location "$repo\desktop"
  Run 'stage payload' { & $python "$repo\scripts\stage_payload.py" src-tauri/payload --replace --check $python }
  Run 'typecheck' { node @flags node_modules\typescript\bin\tsc --noEmit }
  Run 'vite build' { node @flags node_modules\vite\bin\vite.js build }
  '{"build":{"beforeBuildCommand":""}}' | Set-Content -Encoding ascii "$env:TEMP\tauri-nohook.json"
  Run 'tauri build' { node @flags node_modules\@tauri-apps\cli\tauri.js build --config "$env:TEMP\tauri-nohook.json" }
} finally { Pop-Location -ErrorAction SilentlyContinue; Remove-Item Env:RUSTFLAGS, Env:JARVIS_STAGE_NATIVE -ErrorAction SilentlyContinue }
Get-ChildItem "$repo\desktop\src-tauri\target\release\bundle\nsis" -Filter *.exe | Select Name, Length, LastWriteTime

