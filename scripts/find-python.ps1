# Dot-source this, then call Find-Python311. Most PCs have no `py` command, so it is never called without looking first.
function Find-Python311 {
    param([switch]$SkipIris)   # -SkipIris: not Iris's own copy (it is about to be created from this one)
    $places = @()
    if (-not $SkipIris) { $places += Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\venv\Scripts\python.exe' }
    $places += Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\python311\python.exe'
    foreach ($place in $places) { if (Test-Path -LiteralPath $place) { return $place } }
    $before = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        foreach ($try in @(@('py', '-3.11'), @('python3.11'), @('python'))) {
            if (-not (Get-Command $try[0] -CommandType Application -ErrorAction SilentlyContinue)) { continue }
            $options = @($try | Select-Object -Skip 1) + @('-c', 'import sys; print(sys.executable if sys.version_info[:2] == (3, 11) else str())')
            $found = & $try[0] @options 2>$null | Select-Object -First 1
            if ($LASTEXITCODE -eq 0 -and $found -and (Test-Path -LiteralPath $found.Trim())) { return $found.Trim() }
        }
    } finally { $ErrorActionPreference = $before }
    throw 'Python 3.11 was not found on this PC. The Iris app sets up its own copy: open Iris and press Set up. To use these scripts without the app, install Python 3.11 from python.org first.'
}
