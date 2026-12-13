[CmdletBinding()]
param([string]$StudioHome = $env:DEVECO_STUDIO_HOME, [switch]$UseDaemon)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (-not $StudioHome) { throw 'Pass -StudioHome with the installed DevEco Studio directory.' }
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$env:DEVECO_SDK_HOME = Join-Path $StudioHome 'sdk'
$env:JAVA_HOME = Join-Path $StudioHome 'jbr'
$node = Join-Path $StudioHome 'tools\node\node.exe'
$ohpm = Join-Path $StudioHome 'tools\ohpm\bin\ohpm.bat'
$hvigor = Join-Path $StudioHome 'tools\hvigor\bin\hvigorw.js'
$env:Path = "$(Split-Path -Parent $node);$env:JAVA_HOME\bin;$env:Path"
foreach ($file in @($node, $ohpm, $hvigor)) {
    if (-not (Test-Path -LiteralPath $file)) { throw "Missing DevEco tool: $file" }
}
Push-Location -LiteralPath $ProjectRoot
try {
    & $ohpm install --all
    if ($LASTEXITCODE -ne 0) { throw 'OHPM installation failed.' }
    $buildArguments = @('assembleHap', '--mode', 'module', '-p', 'product=default', '-p', 'module=entry@default', '-p', 'buildMode=debug')
    if (-not $UseDaemon) { $buildArguments += '--no-daemon' }
    & $node $hvigor @buildArguments
    if ($LASTEXITCODE -ne 0) { throw 'Hvigor build failed; inspect the preceding error.' }
} finally {
    Pop-Location
}
