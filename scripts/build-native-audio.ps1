<#
.SYNOPSIS
  Builds native\target\release\jarvis-audio.exe with an OPTIMISED libopus.

.DESCRIPTION
  The crates that bundle libopus (audiopus_sys, libopus_sys) build it through the Rust `cmake` crate, which on MSVC replaces
  CMake's Release flags and so compiles libopus WITHOUT /O2: measured 3.1x slower than FFmpeg's libopus (1.34 ms against
  0.43 ms per 20 ms packet, docs/performance/AUDIO_ENGINE.md). This script builds libopus itself with CMake (Release, /O2,
  runtime SIMD dispatch) from the source the crate ships, then points the crate at it (LIBOPUS_LIB_DIR) so cargo only links it.

  Needs the Visual Studio Build Tools (cl, CMake). Nothing is downloaded except crates cargo already needs.
#>
[CmdletBinding()]
param(
    [string]$Native = '',
    [switch]$Test
)
$ErrorActionPreference = 'Stop'
if (-not $Native) {
    $here = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
    $Native = Join-Path (Split-Path -Parent $here) 'native'
}

$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$studio = if (Test-Path $vswhere) { & $vswhere -latest -products * -property installationPath } else { $null }
if (-not $studio) { throw 'Visual Studio Build Tools were not found (vswhere).' }
$cmakeBin = Join-Path $studio 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin'
if (-not (Get-Command cmake -ErrorAction SilentlyContinue)) {
    if (-not (Test-Path (Join-Path $cmakeBin 'cmake.exe'))) { throw 'cmake was not found.' }
    $env:Path += ";$cmakeBin"
}

Push-Location $Native
try {
    # Make sure the crate sources are present, then find the libopus source it bundles.
    cargo fetch --locked | Out-Null
    $source = Get-ChildItem (Join-Path $env:USERPROFILE '.cargo\registry\src\*\libopus_sys-*\opus') -Directory | Sort-Object FullName | Select-Object -Last 1
    if (-not $source) { throw 'libopus_sys source not found in the cargo registry.' }
    $out = Join-Path $Native 'target\libopus'
    $build = Join-Path $out 'build'
    $prefix = Join-Path $out 'install'
    if (-not (Test-Path (Join-Path $prefix 'lib\opus.lib'))) {
        $generator = (cmake --help | Select-String -Pattern '^\*?\s+(Visual Studio \d+ \d+)').Matches | Select-Object -First 1
        $generatorName = if ($generator) { $generator.Groups[1].Value } else { 'Visual Studio 17 2022' }
        $configure = @('-S', $source.FullName, '-B', $build, '-G', $generatorName, '-A', 'x64',
                       '-DCMAKE_POLICY_VERSION_MINIMUM=3.5', '-DBUILD_SHARED_LIBS=OFF', '-DOPUS_BUILD_TESTING=OFF',
                       '-DOPUS_BUILD_PROGRAMS=OFF', "-DCMAKE_INSTALL_PREFIX=$prefix", '-DCMAKE_INSTALL_LIBDIR=lib')
        cmake @configure
        if ($LASTEXITCODE) { throw 'cmake configure failed.' }
        cmake --build $build --config Release --target install -j 8
        if ($LASTEXITCODE) { throw 'libopus build failed.' }
    }
    $env:LIBOPUS_LIB_DIR = $prefix
    $env:LIBOPUS_STATIC = '1'
    $env:CMAKE_POLICY_VERSION_MINIMUM = '3.5'
    if ($Test) { cargo test --release -p jarvis-audio; if ($LASTEXITCODE) { throw 'cargo test failed.' } }
    cargo build --release -p jarvis-audio
    if ($LASTEXITCODE) { throw 'cargo build failed.' }
    $exe = Join-Path $Native 'target\release\jarvis-audio.exe'
    & $exe info
    # Guard against an unoptimised libopus: an optimised build encodes a 20 ms packet in well under a millisecond here
    # (0.37 ms; the unoptimised one 1.3 ms).
    & $exe bench-encode 5
}
finally { Pop-Location }
