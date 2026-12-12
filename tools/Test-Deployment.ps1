[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$EngineSdk,
    [Parameter(Mandatory)][string]$Catalog,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [string]$Cmake = 'cmake',
    [string]$Python = 'python'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = Split-Path -Parent $PSScriptRoot
$build = Join-Path $OutputDirectory 'build'
$package = Join-Path $OutputDirectory 'package'
$catalogRoot = (Resolve-Path -LiteralPath $Catalog).Path
$sdkRoot = (Resolve-Path -LiteralPath $EngineSdk).Path
$manifest = Get-Content -LiteralPath (Join-Path $sdkRoot 'manifest.json') -Raw | ConvertFrom-Json
$catalogManifest = Get-Content -LiteralPath (Join-Path $catalogRoot 'manifest.json') -Raw | ConvertFrom-Json

& $Cmake -S $root -B $build -A x64 "-DCatgirlEngine_DIR=$sdkRoot/$($manifest.cmakeDirectory)" "-DCATGIRLCLI_ENGINE_SDK_VERSION=$($manifest.version)"
& $Cmake --build $build --config Release --parallel
& $Cmake --install $build --config Release --prefix $package
& $Python -B (Join-Path $root 'tests/check_parity.py') `
    --cli (Join-Path $package 'bin/catgirl-scene25.exe') --catalog $catalogRoot --sdk $sdkRoot `
    --baseline (Join-Path $root 'tests/reference/scene25-2.5.2-win-x64.json') `
    --output (Join-Path $OutputDirectory 'parity')

@{
    sdkId = $manifest.sdkId
    catalogRef = $catalogManifest.catalogRef
    catalogGraphSha256 = $catalogManifest.graphSha256
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $package 'deployment-inputs.json')
