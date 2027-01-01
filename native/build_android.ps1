# Build the Android C++ core: outputs libtimetable_core.so per ABI into the app module jniLibs.
# Usage: powershell -ExecutionPolicy Bypass -File native\build_android.ps1 [-Abi arm64-v8a,armeabi-v7a,x86_64] [-Api 26]
param(
    [string[]]$Abi = @('arm64-v8a', 'armeabi-v7a', 'x86_64'),
    [int]$Api = 26
)

$ErrorActionPreference = 'Stop'

$ndk = if ($env:ANDROID_NDK_HOME) { $env:ANDROID_NDK_HOME } else { 'C:\Users\10324\.local\lib\android-ndk-r27c' }
if (-not (Test-Path $ndk)) { throw "Android NDK not found: $ndk" }

$nativeDir = $PSScriptRoot
$root = Split-Path -Parent $nativeDir
$toolchain = Join-Path $ndk 'toolchains/llvm/prebuilt/windows-x86_64/bin'
$jniLibsRoots = @(
    (Join-Path $root 'timetable/teacher/src/main/jniLibs'),
    (Join-Path $root 'timetable/app/src/main/jniLibs')
)

$abiTarget = @{
    'arm64-v8a'   = 'aarch64-linux-android'
    'armeabi-v7a' = 'armv7a-linux-androideabi'
    'x86_64'      = 'x86_64-linux-android'
}

Push-Location $root
try {
    $sources = Get-ChildItem -Path (Join-Path $nativeDir 'src') -Filter *.cpp -File |
        ForEach-Object { Join-Path 'native/src' $_.Name }
    $sources += 'native/jni/jni_bridge.cpp'

    foreach ($arch in $Abi) {
        if (-not $abiTarget.ContainsKey($arch)) { throw "unsupported ABI: $arch" }
        # Windows 版 NDK 提供的是 .cmd 包装器，Linux/macOS 上是对应的可执行文件
        $clangName = "{0}{1}-clang++" -f $abiTarget[$arch], $Api
        $clang = Join-Path $toolchain ($clangName + '.cmd')
        if (-not (Test-Path $clang)) {
            $clang = Join-Path $toolchain $clangName
        }
        if (-not (Test-Path $clang)) { throw "clang++ not found: $clang" }

        $soOut = "native/build/android/$arch/libtimetable_core.so"
        New-Item -ItemType Directory -Force -Path "native/build/android/$arch" | Out-Null

        $arguments = @(
            '-std=c++17', '-O2', '-shared', '-fPIC',
            '-I', 'native/include',
            '-finput-charset=UTF-8', '-fexec-charset=UTF-8',
            '-DTT_BUILD_DLL', '-Wall', '-Wextra', '-Wno-unused-parameter'
        ) + $sources + @(
            '-o', $soOut,
            '-static-libstdc++', '-llog'
        )

        Write-Host ("compiling {0} ({1} sources) ..." -f $arch, $sources.Count)
        & $clang @arguments
        if ($LASTEXITCODE -ne 0) { throw "build failed for $arch" }

        foreach ($libs in $jniLibsRoots) {
            $targetDir = Join-Path $libs $arch
            New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
            Copy-Item -LiteralPath (Join-Path $root $soOut) -Destination $targetDir -Force
        }
        $size = [math]::Round((Get-Item (Join-Path $root $soOut)).Length / 1MB, 2)
        Write-Host ("done: {0} ({1} MB)" -f $soOut, $size)
    }
}
finally {
    Pop-Location
}
