# Build the public release files: the Iris Desktop installer and the Android APK, without any of the build
# machine's personal values, then check them with scripts/check_release_privacy.py (public launch).
#
#   .\scripts\build-release.ps1 [-SkipDesktop] [-SkipAndroid] [-Unsigned] [-OutDir <folder>]
#
# - Rust and C/C++ paths under your home folder are written as "~" (they would otherwise name your Windows account).
# - The APK is built WITHOUT android/local.properties' jarvis.url: each user enters their own PC's address in setup.
# - The check needs your private list (%LOCALAPPDATA%\OpenJarvisLocal\release-private.txt, one value per line).
# - After the personal-values check, scripts/release_privacy_scan.py scans the same files for generic secrets and personal data
#   (exit 1 = findings: look at them; nothing is hidden), then the installer, APK and AAB are copied into a new folder
#   <OutDir>\<timestamp> and scripts/make_checksums.py writes SHA256SUMS.txt there and verifies it.
# -Unsigned never looks for the release key (a dry run on any machine: the APK stays unsigned).
# Nothing is signed or published here: signing and publishing need the owner's approval.
param([switch]$SkipDesktop, [switch]$SkipAndroid, [switch]$Unsigned, [string]$OutDir = (Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\release-candidate'))
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\venv\Scripts\python.exe'
$home_ = $env:USERPROFILE
$outputs = @()

# The full version (VERSION and PRERELEASE: jarvis_core/version.py) comes first: a build that can't say which one it is stops here.
$version = & $python (Join-Path $repo 'jarvis_core\version.py')
if ($LASTEXITCODE -ne 0 -or -not $version) { throw 'The version is not set (see above). Nothing was built.' }
if (-not $SkipAndroid -and $version -match '-beta\.\d+\.\d+$') {
    throw "The Android build can't carry $version yet (android/app/build.gradle.kts knows beta.N only). Use -SkipAndroid."
}
Write-Output "Building Iris $version."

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
        # Import the staged copy first: Beta 2 shipped without a folder its server needs, and only a clean PC showed it.
        & $python (Join-Path $repo 'scripts\stage_payload.py') 'src-tauri/payload' --replace --check $python 2>&1 | ForEach-Object { "$_" }
        if ($LASTEXITCODE -ne 0) { throw "the staged payload does not import ($LASTEXITCODE)" }
        npx tauri build 2>&1 | ForEach-Object { "$_" }
        $ErrorActionPreference = 'Stop'
        if ($LASTEXITCODE -ne 0) { throw "tauri build failed ($LASTEXITCODE)" }
    } finally {
        Remove-Item Env:RUSTFLAGS -ErrorAction SilentlyContinue
        Remove-Item Env:JARVIS_STAGE_NATIVE -ErrorAction SilentlyContinue
        Pop-Location
    }
    $outputs += Join-Path $repo 'desktop\src-tauri\target\release\iris-desktop.exe'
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
        if (-not $Unsigned) {
            $ErrorActionPreference = 'Continue'
            & $python (Join-Path $repo 'scripts\android_signing.py') env 2>$null | Out-Null
            $ErrorActionPreference = 'Stop'
        }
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
    # Same folder rule as android/build.gradle.kts: JARVIS_ANDROID_BUILD_DIR overrides the default build folder.
    $buildRoot = if ($env:JARVIS_ANDROID_BUILD_DIR) { $env:JARVIS_ANDROID_BUILD_DIR } else { Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\android-build' }
    $build = Join-Path $buildRoot 'app\outputs'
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

# Generic secret and personal-data scan of the same files (archives are read one level deep). Exit 1 = findings, 2 = error.
& $python (Join-Path $repo 'scripts\release_privacy_scan.py') @outputs
if ($LASTEXITCODE -ne 0) { throw "release_privacy_scan.py reported findings or failed ($LASTEXITCODE; see above). Nothing is ready to publish." }

# Distribution files only (installer, APK, AAB; not the bare exe) in a fresh folder, then SHA256SUMS.txt and a verify.
$dist = @($outputs | Where-Object { $_ -notlike '*\iris-desktop.exe' })
if ($dist.Count -eq 0) { throw 'No installer, APK or AAB was produced; nothing to checksum.' }
$stage = Join-Path $OutDir (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Force $stage | Out-Null
foreach ($file in $dist) { Copy-Item -LiteralPath $file -Destination $stage }
& $python (Join-Path $repo 'scripts\make_checksums.py') create $stage
if ($LASTEXITCODE -ne 0) { throw "make_checksums.py create failed ($LASTEXITCODE)" }
& $python (Join-Path $repo 'scripts\make_checksums.py') verify $stage
if ($LASTEXITCODE -ne 0) { throw "make_checksums.py verify failed ($LASTEXITCODE)" }
Write-Output "Iris $version`: release files built and checked: no personal values found, privacy scan clean. SHA256SUMS.txt is in $stage. Not published."
Write-Output 'The Windows installer is unsigned (this script has no Authenticode step); the APK is signed only if the apksigner line above appeared.'
