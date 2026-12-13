# =============================================================================
#  Build the Windows installer with Inno Setup (ISCC).
#
#  Reads the version from the VERSION file and the product naming from
#  CMakeLists.txt (via packaging/common.ps1), locates the built artifacts in
#  the CMake build tree, stages them into a clean layout and then invokes ISCC
#  against that staging directory.
#
#  Staging (rather than pointing Inno straight at the build tree) keeps the
#  .iss simple and makes a missing artifact a loud error instead of a silently
#  empty installer. It mirrors the Linux/macOS packaging scripts.
#
#  Usage:
#    pwsh packaging/windows/build_installer.ps1 [-Config Release] [-BuildDir build\win]
#
#  Requires Inno Setup 6+ (iscc.exe on PATH, or set -Iscc).
# =============================================================================
[CmdletBinding()]
param(
    [string]$Config   = "Release",
    [string]$BuildDir = "",
    [string]$Iscc     = "iscc"
)

$ErrorActionPreference = "Stop"

$Here        = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $Here "..\common.ps1")

if ([string]::IsNullOrEmpty($BuildDir)) {
    # Every platform is generated into its own build\<platform> folder (see the justfile).
    $BuildDir = if ($env:BUILD_DIR) { $env:BUILD_DIR } else { Join-Path $ProjectRoot "build\win" }
}
$BuildDir = [System.IO.Path]::GetFullPath($BuildDir, (Get-Location).Path)

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

# -----------------------------------------------------------------------------
# Locate built artifacts in the build tree, skipping third-party bundles under
# externals/ and _deps/, anything nested inside a plugin bundle (the binary of
# a bundle is named like the bundle) and preferring the requested configuration
# directory.
# -----------------------------------------------------------------------------
function Find-Artifact([string]$Pattern, [bool]$AnyConfig = $false) {
    Get-ChildItem -Path $BuildDir -Recurse -Force -Filter $Pattern -ErrorAction SilentlyContinue |
        Where-Object {
            $_.FullName -notmatch '[\\/](externals|_deps)[\\/]' -and
            $_.FullName -notmatch '\.(vst3|clap|lv2|aaxplugin)[\\/]' -and
            ($AnyConfig -or $_.FullName -match "[\\/]$([regex]::Escape($Config))[\\/]")
        } |
        Select-Object -First 1
}

$Stage = Join-Path $DistDir "win-stage"
if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
New-Item -ItemType Directory -Force -Path $Stage | Out-Null

$defines = @()
$staged  = @()

function Stage-Artifact([string]$Pattern, [string]$SubDir, [string]$Define, [string]$DestName = "", [bool]$AnyConfig = $false) {
    $item = Find-Artifact $Pattern $AnyConfig
    if ($null -eq $item) {
        Write-Host "warning: no artifact matching '$Pattern' for $Config; skipping."
        return
    }
    $destRoot = Join-Path $Stage $SubDir
    New-Item -ItemType Directory -Force -Path $destRoot | Out-Null
    $target = if ($DestName) { Join-Path $destRoot $DestName } else { Join-Path $destRoot $item.Name }
    if ($item.PSIsContainer) {
        Copy-Item -Recurse -Force $item.FullName $target
    } else {
        Copy-Item -Force $item.FullName $target
    }
    Write-Host "==> Staged $($item.Name) -> $SubDir"
    $script:defines += "/D$Define=1"
    $script:staged  += $SubDir
}

# YUP names every plugin after PLUGIN_PRODUCT_NAME and builds each format in a
# folder of its own. VST3 and LV2 are "<name>.vst3" / "<name>.lv2" bundle
# folders, CLAP is a single "<name>.clap" DLL. Copy-Item handles either form.
# Only look for what the build was configured to produce.
$BuildApp    = Test-BuildOption $BuildDir "BUILD_APP"
$BuildPlugin = Test-BuildOption $BuildDir "BUILD_PLUGIN"

if ($BuildPlugin) {
    if (Test-BuildOption $BuildDir "PLUGIN_BUILD_VST3") { Stage-Artifact "$PluginProductName.vst3" "VST3" "HaveVst3" }
    if (Test-BuildOption $BuildDir "PLUGIN_BUILD_CLAP") { Stage-Artifact "$PluginProductName.clap" "CLAP" "HaveClap" }
    if (Test-BuildOption $BuildDir "PLUGIN_BUILD_LV2")  { Stage-Artifact "$PluginProductName.lv2"  "LV2"  "HaveLv2" }
    # AAX is a "<name>.aaxplugin\Contents\x64\<name>.aaxplugin" directory bundle
    # that YUP writes straight into the build folder, outside any <Config> folder.
    Stage-Artifact "$PluginProductName.aaxplugin" "AAX" "HaveAax" "" $true
    if (Test-BuildOption $BuildDir "PLUGIN_BUILD_STANDALONE") {
        Stage-Artifact "$PluginProductName.exe" "Standalone" "HaveStandalone" "$PluginProductName.exe"
    }
}
if ($BuildApp) {
    Stage-Artifact "$AppProductName.exe" "App" "HaveApp" "$AppProductName.exe"
}

if ($staged.Count -eq 0) {
    throw "No artifacts found under '$BuildDir' for config '$Config'. Build the project first (e.g. 'just build')."
}

$Iss = Join-Path $Here "installer.iss"

Write-Host "==> Building Windows installer $ProductName $Version ($Config)"

$isccArgs = @(
    "/DMyAppId=$InstallerGuid",
    "/DMyAppName=$ProductName",
    "/DMyAppSlug=$ProductSlug",
    "/DMyAppVersion=$Version",
    "/DMyCompany=$CompanyName",
    "/DMyAppURL=$ProductUrl",
    "/DMyAppDescription=$ProductDescription",
    "/DMyAppExeName=$AppProductName",
    "/DMyPluginName=$PluginProductName",
    "/DStageDir=$Stage",
    "/DOutputDir=$DistDir",
    "/DIconFile=$(Join-Path $ProjectRoot 'assets\app-icon.ico')"
) + $defines + @($Iss)

& $Iscc @isccArgs

if ($LASTEXITCODE -ne 0) {
    throw "ISCC failed with exit code $LASTEXITCODE"
}

Write-Host "==> Installer written to $DistDir"
