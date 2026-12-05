# Build the public release files: the Jarvis Desktop installer and the Android APK, without any of the build
# machine's personal values, then check them with scripts/check_release_privacy.py (public launch).
#
#   .\scripts\build-release.ps1 [-SkipDesktop] [-SkipAndroid]
#
# - Rust and C/C++ paths under your home folder are written as "~" (they would otherwise name your Windows account).
# - The APK is built WITHOUT android/local.properties' jarvis.url: each user enters their own PC's address in setup.
# - The check needs your private list (%LOCALAPPDATA%\OpenJarvisLocal\release-private.txt, one value per line).
# Nothing is signed or published here: signing and publishing need the owner's approval.
param([switch]$SkipDesktop, [switch]$SkipAndroid)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\venv\Scripts\python.exe'
$home_ = $env:USERPROFILE
$outputs = @()

if (-not $SkipDesktop) {
    Push-Location (Join-Path $repo 'desktop')
    try {
        # Rust: remap the home folder (cargo registry, rustup) and the repository itself.
        $env:RUSTFLAGS = "--remap-path-prefix=$home_=~ --remap-path-prefix=$repo=jarvis"
        # Windows PowerShell 5.1 turns a native tool's stderr into errors under 'Stop': judge by the exit code instead.
        $ErrorActionPreference = 'Continue'
        # The native video worker (Rust) is built with the same remapping and staged by stage_payload.py.
        cargo build --release --manifest-path (Join-Path $repo 'native\Cargo.toml') -p jarvis-video 2>&1 | ForEach-Object { "$_" }
        if ($LASTEXITCODE -ne 0) { throw "cargo build of jarvis-video failed ($LASTEXITCODE)" }
        $env:JARVIS_STAGE_NATIVE = '1'
        npx tauri build 2>&1 | ForEach-Object { "$_" }
        $ErrorActionPreference = 'Stop'
        if ($LASTEXITCODE -ne 0) { throw "tauri build failed ($LASTEXITCODE)" }
    } finally {
        Remove-Item Env:RUSTFLAGS -ErrorAction SilentlyContinue
        Remove-Item Env:JARVIS_STAGE_NATIVE -ErrorAction SilentlyContinue
        Pop-Location
    }
    $outputs += Join-Path $repo 'desktop\src-tauri\target\release\jarvis-desktop.exe'
    $outputs += Get-ChildItem (Join-Path $repo 'desktop\src-tauri\target\release\bundle\nsis\*.exe') | ForEach-Object FullName
}

if (-not $SkipAndroid) {
    Push-Location (Join-Path $repo 'android')
    try {
        # llama.cpp is compiled from a folder whose path names no account: OpenMP's source-location strings use the
        # full path and ignore -ffile-prefix-map. A junction under Public points at the real source (no copy).
        $llamaReal = if ($env:LLAMA_SRC) { $env:LLAMA_SRC } else { Join-Path $home_ 'sdk\llama.cpp-v1.0.0' }
        $llamaLink = Join-Path $env:PUBLIC 'jarvis-build\llama.cpp'
        if (-not (Test-Path $llamaLink)) {
            New-Item -ItemType Directory -Force (Split-Path $llamaLink) | Out-Null
            New-Item -ItemType Junction -Path $llamaLink -Target $llamaReal | Out-Null
        }
        # Signed when the release key exists (scripts/android_signing.py): its details go to Gradle in the
        # environment for this build only, from a temporary file that is deleted at once; never printed.
        $signed = $false
        $envFile = Join-Path $env:TEMP "jarvis-signing-$PID.txt"
        $env:JARVIS_SIGNING_ENV_FILE = $envFile
        $ErrorActionPreference = 'Continue'
        & $python (Join-Path $repo 'scripts\android_signing.py') env 2>$null | Out-Null
        $ErrorActionPreference = 'Stop'
        Remove-Item Env:JARVIS_SIGNING_ENV_FILE
        if (Test-Path -LiteralPath $envFile) {
            $keystore, $alias, $password = Get-Content -LiteralPath $envFile
            Remove-Item -LiteralPath $envFile -Force
            $env:JARVIS_KEYSTORE = $keystore; $env:JARVIS_KEY_ALIAS = $alias; $env:JARVIS_KEYSTORE_PASSWORD = $password
            $signed = $true
        } else {
            Write-Output 'No Android release key (python scripts\android_signing.py create): the APK stays unsigned.'
        }
        try {
            # -PjarvisUrl= (empty) overrides local.properties: the public APK carries no PC address.
            # bundleRelease: the AAB for Google Play, signed with the same key.
            $ErrorActionPreference = 'Continue'
            .\gradlew.bat assembleRelease bundleRelease -PjarvisUrl= "-PllamaSrc=$llamaLink" 2>&1 | ForEach-Object { "$_" }
            $ErrorActionPreference = 'Stop'
            if ($LASTEXITCODE -ne 0) { throw "gradle assembleRelease bundleRelease failed ($LASTEXITCODE)" }
        } finally {
            Remove-Item Env:JARVIS_KEYSTORE, Env:JARVIS_KEY_ALIAS, Env:JARVIS_KEYSTORE_PASSWORD -ErrorAction SilentlyContinue
        }
    } finally { Pop-Location }
    $build = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\android-build\app\outputs'
    $apks = Get-ChildItem (Join-Path $build 'apk\release\*.apk') | ForEach-Object FullName
    $outputs += $apks
    $outputs += Get-ChildItem (Join-Path $build 'bundle\release\*.aab') -ErrorAction SilentlyContinue | ForEach-Object FullName
    if ($signed) {
        # The signature must check out with Android's own tool before anything is called signed.
        $apksigner = Get-ChildItem (Join-Path $env:ANDROID_HOME 'build-tools') -Recurse -Filter apksigner.bat |
            Sort-Object FullName | Select-Object -Last 1 -ExpandProperty FullName
        foreach ($apk in $apks) {
            $ErrorActionPreference = 'Continue'
            & $apksigner verify --print-certs $apk 2>&1 | Select-String 'Signer #1 certificate DN' | ForEach-Object { "$_" }
            $code = $LASTEXITCODE
            $ErrorActionPreference = 'Stop'
            if ($code -ne 0) { throw "apksigner could not verify $apk" }
        }
    }
}

& $python (Join-Path $repo 'scripts\check_release_privacy.py') @outputs
if ($LASTEXITCODE -ne 0) { throw 'Personal values found in the release files (see above). Nothing is ready to publish.' }
Write-Output 'Release files built and checked: no personal values found. Not published.'
