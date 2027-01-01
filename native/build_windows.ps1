# Build the Windows C++ core: outputs timetable_core.dll next to the app.
# Usage: powershell -ExecutionPolicy Bypass -File native\build_windows.ps1 [-OutDir <dir>]
param(
    [string]$OutDir = ""
)

$ErrorActionPreference = 'Stop'

$gxx = 'C:\msys64\ucrt64\bin\g++.exe'
if (-not (Test-Path $gxx)) {
    throw "g++ not found: $gxx (MSYS2 UCRT64 toolchain required)"
}

$nativeDir = $PSScriptRoot
$root = Split-Path -Parent $nativeDir
$out = if ($OutDir) { $OutDir } else { $root }

# g++ only accepts relative paths here: the repo path contains non-ASCII characters.
Push-Location $root
try {
    $sources = Get-ChildItem -Path (Join-Path $nativeDir 'src') -Filter *.cpp -File |
        ForEach-Object { Join-Path 'native/src' $_.Name }

    # JNI bridge so desktop Kotlin can call the very same DLL.
    $jniFlags = @()
    $jdkHomes = @('C:\Program Files\Microsoft\jdk-17.0.21.21-hotspot')
    $jdkHomes += Get-ChildItem 'C:\Program Files\Microsoft' -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like 'jdk*' } | ForEach-Object { $_.FullName }
    $jdkInclude = $null
    foreach ($jdkHome in $jdkHomes) {
        $candidate = Join-Path $jdkHome 'include'
        if (Test-Path (Join-Path $candidate 'jni.h')) { $jdkInclude = $candidate; break }
    }
    if ($jdkInclude) {
        $sources += 'native/jni/jni_bridge.cpp'
        $jniFlags = @('-I', $jdkInclude, '-I', (Join-Path $jdkInclude 'win32'))
    }
    else {
        Write-Host "warning: jni.h not found, JNI bridge skipped"
    }

    if (-not $sources) { throw "no .cpp sources under native/src" }

    # Engine / render versions for core.version.info, kept in sync with core/version.py
    $version = '0.0.0'
    $renderVersion = '0.0.0.0'
    $versionFile = Join-Path $root 'core/version.py'
    if (Test-Path $versionFile) {
        $match = Select-String -Path $versionFile -Pattern '_FALLBACK_VERSION\s*=\s*"([^"]+)"' |
            Select-Object -First 1
        if ($match) { $version = $match.Matches[0].Groups[1].Value }
        $rmatch = Select-String -Path $versionFile -Pattern '_FALLBACK_RENDER_VERSION\s*=\s*"([^"]+)"' |
            Select-Object -First 1
        if ($rmatch) { $renderVersion = $rmatch.Matches[0].Groups[1].Value }
    }

    New-Item -ItemType Directory -Force -Path 'native/build' | Out-Null
    $relativeDll = 'native/build/timetable_core.dll'

    $arguments = @(
        '-std=c++17', '-O2', '-shared',
        '-I', 'native/include'
    ) + $jniFlags + @(
        '-finput-charset=UTF-8', '-fexec-charset=UTF-8',
        '-DTT_BUILD_DLL', '-DWIN32_LEAN_AND_MEAN', '-D_WIN32_WINNT=0x0601',
        ('-DTT_APP_VERSION=\"' + $version + '\"'),
        ('-DTT_RENDER_VERSION=\"' + $renderVersion + '\"'),
        '-Wall', '-Wextra', '-Wno-unused-parameter'
    ) + $sources + @(
        '-o', $relativeDll,
        '-static-libgcc', '-static-libstdc++', '-static',
        '-lws2_32', '-lwinhttp', '-lbcrypt', '-lole32', '-lshell32', '-luser32'
    )

    Write-Host ("compiling C++ core engine {0} / render {1}, {2} sources ..." -f $version, $renderVersion, $sources.Count)
    & $gxx @arguments
    if ($LASTEXITCODE -ne 0) { throw "build failed, g++ exit code $LASTEXITCODE" }
}
finally {
    Pop-Location
}

New-Item -ItemType Directory -Force -Path $out | Out-Null
$target = Join-Path $out 'timetable_core.dll'
Copy-Item -LiteralPath (Join-Path $root 'native/build/timetable_core.dll') -Destination $target -Force

$size = [math]::Round((Get-Item $target).Length / 1MB, 2)
Write-Host ("done: {0} ({1} MB)" -f $target, $size)
