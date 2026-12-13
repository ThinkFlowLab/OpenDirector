[CmdletBinding()]
param([string]$SdkHome = '', [string]$HnpCli = '', [string]$Node = '')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$ProjectRoot = Split-Path -Parent $PSScriptRoot
function Run-Tool([string]$File, [string[]]$Arguments) {
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Tool failed with exit code ${LASTEXITCODE}: $File" }
}
if (-not $HnpCli) {
    $cmd = Get-Command hnpcli.exe -ErrorAction SilentlyContinue
    if ($cmd) { $HnpCli = $cmd.Source }
}
if (-not $SdkHome -and $env:DEVECO_SDK_HOME) { $SdkHome = $env:DEVECO_SDK_HOME }
$local = Join-Path $ProjectRoot 'paths.local.json'
if (Test-Path -LiteralPath $local) {
    $settings = Get-Content -LiteralPath $local -Raw | ConvertFrom-Json
    if (-not $SdkHome -and $settings.PSObject.Properties['sdkHome']) { $SdkHome = $settings.sdkHome }
    if (-not $HnpCli -and $settings.PSObject.Properties['hnpcli']) { $HnpCli = $settings.hnpcli }
}
if (-not $SdkHome -and $HnpCli) { $SdkHome = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $HnpCli))) }
if (-not $SdkHome) { $SdkHome = 'D:\program\Huawei\DevEco Studio\sdk' }
$platform = ''
foreach ($name in @('openharmony', 'HarmonyOS')) {
    $candidate = Join-Path $SdkHome "default\$name"
    if (Test-Path -LiteralPath (Join-Path $candidate 'native\build\cmake\ohos.toolchain.cmake')) { $platform = $candidate; break }
}
if (-not $platform) { throw 'Cannot find the native SDK. Set sdkHome in paths.local.json (see paths.local.example.json).' }
if (-not $HnpCli) { $HnpCli = Join-Path $platform 'toolchains\hnpcli.exe' }
$cmake = Join-Path $platform 'native\build-tools\cmake\bin\cmake.exe'
$ninja = Join-Path $platform 'native\build-tools\cmake\bin\ninja.exe'
$toolchain = Join-Path $platform 'native\build\cmake\ohos.toolchain.cmake'
foreach ($file in @($HnpCli, $cmake, $ninja, $toolchain)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Required SDK tool not found: $file" }
}
$work = Join-Path $ProjectRoot '.hnp-work'
$stage = Join-Path $work 'opendirectorruntime'
$build = Join-Path $work 'zlib-build'
$packed = Join-Path $work 'packed'
$targetDir = Join-Path $ProjectRoot 'hnp\arm64-v8a'
foreach ($dir in @($work, $stage, $build, $packed, $targetDir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
Write-Host "Native SDK: $platform"
if (-not $Node) {
    $studio = Split-Path -Parent $SdkHome
    $Node = Join-Path $studio 'tools\node\node.exe'
}
if (-not (Test-Path -LiteralPath $Node -PathType Leaf)) {
    $nodeCommand = Get-Command node.exe -ErrorAction SilentlyContinue
    if ($nodeCommand) { $Node = $nodeCommand.Source }
}
if (-not (Test-Path -LiteralPath $Node -PathType Leaf)) { throw 'DevEco Node.js was not found. Pass -Node with the IDE node.exe path.' }
Run-Tool $Node @((Join-Path $ProjectRoot 'scripts\prepare-runtime.cjs'), $stage)
Run-Tool $cmake @('-S', (Join-Path $ProjectRoot 'native\zlib'), '-B', $build, '-G', 'Ninja', "-DCMAKE_MAKE_PROGRAM=$ninja", "-DCMAKE_TOOLCHAIN_FILE=$toolchain", '-DOHOS_ARCH=arm64-v8a', '-DOHOS_PLATFORM=OHOS', '-DOHOS_SDK_NATIVE_PLATFORM=ohos-26', '-DCMAKE_BUILD_TYPE=Release', "-DCMAKE_INSTALL_PREFIX=$stage")
Run-Tool $cmake @('--build', $build, '--config', 'Release')
Run-Tool $cmake @('--install', $build, '--config', 'Release')
$extraPath = Join-Path $ProjectRoot 'runtime\extra-libraries.json'
if (Test-Path -LiteralPath $extraPath) {
    $extra = Get-Content -LiteralPath $extraPath -Raw | ConvertFrom-Json
    foreach ($item in $extra.files) {
        $source = Join-Path $platform $item.sdkRelativePath
        if ((Get-Item -LiteralPath $source).Length -ne $item.size -or (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant() -ne $item.sha256) {
            throw "SDK runtime support differs from the fixed inventory: $($item.name)"
        }
        $destination = Join-Path $stage $item.destination
        New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force | Out-Null
        Copy-Item -LiteralPath $source -Destination $destination -Force
    }
}
$binary = Join-Path $stage 'bin\python3.12'
$bytes = [System.IO.File]::ReadAllBytes($binary)
if ($bytes.Length -lt 64 -or $bytes[0] -ne 127 -or $bytes[1] -ne 69 -or $bytes[2] -ne 76 -or $bytes[3] -ne 70 -or $bytes[4] -ne 2 -or $bytes[5] -ne 1 -or [BitConverter]::ToUInt16($bytes,18) -ne 183) {
    throw 'Python is not a little-endian AArch64 ELF. Do not pack Windows or Linux host output.'
}
Copy-Item -LiteralPath (Join-Path $ProjectRoot 'runtime\hnp.json') -Destination (Join-Path $stage 'hnp.json') -Force
$generated = Join-Path $packed 'opendirectorruntime.hnp'
if (Test-Path -LiteralPath $generated) { Remove-Item -LiteralPath $generated }
Run-Tool $HnpCli @('pack', '-i', $stage, '-o', $packed)
if (-not (Test-Path -LiteralPath $generated -PathType Leaf)) { throw 'hnpcli did not create opendirectorruntime.hnp.' }
Copy-Item -LiteralPath $generated -Destination (Join-Path $targetDir 'opendirectorruntime.hnp') -Force
Write-Host 'HNP prepared: hnp/arm64-v8a/opendirectorruntime.hnp'
