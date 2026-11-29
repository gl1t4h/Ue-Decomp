#Requires -Version 5.1
<#
.SYNOPSIS
    Fetch the container tools (repak, retoc) and the jmap reflection dumper into tools/bin.

.DESCRIPTION
    Resolves the latest GitHub release of each tool, downloads the Windows asset, extracts the
    executable into tools/bin. Idempotent: existing binaries are kept unless -Force is passed.

.PARAMETER Dest
    Destination directory. Default: <repo>/tools/bin

.PARAMETER Force
    Re-download even when the executable already exists.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts/setup_tools.ps1
#>
[CmdletBinding()]
param(
    [string]$Dest,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'

# Resolved here rather than in the param default: $PSScriptRoot is not reliably bound
# while default values are evaluated under -File.
if (-not $Dest) {
    $scriptRoot = $PSScriptRoot
    if (-not $scriptRoot) { $scriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path }
    $Dest = Join-Path (Split-Path -Parent $scriptRoot) 'tools/bin'
}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$repos = @(
    @{ Name = 'repak'; Repo = 'trumank/repak'; Exe = 'repak.exe' },
    @{ Name = 'retoc'; Repo = 'trumank/retoc'; Exe = 'retoc.exe' },
    # jmap dumps the .usmap mappings from a running game - see docs/05-blueprints.md
    @{ Name = 'jmap';  Repo = 'trumank/jmap';  Exe = 'jmap_dumper.exe' }
)

function Get-ReleaseAsset {
    param([string]$Repo)

    $headers = @{ 'User-Agent' = 'ue-decomp-setup' }
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" `
                                 -Headers $headers
    $assets = $release.assets | Where-Object { $_.name -match 'windows|win64|win-' }
    if (-not $assets) { $assets = $release.assets }
    $pick = $assets | Where-Object { $_.name -match '\.zip$' } | Select-Object -First 1
    if (-not $pick) { $pick = $assets | Select-Object -First 1 }
    if (-not $pick) { throw "no downloadable asset in the latest $Repo release" }
    return [pscustomobject]@{
        Tag  = $release.tag_name
        Name = $pick.name
        Url  = $pick.browser_download_url
    }
}

New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$staging = Join-Path ([IO.Path]::GetTempPath()) ("ue-decomp-" + [guid]::NewGuid())

try {
    foreach ($tool in $repos) {
        $exe = Join-Path $Dest $tool.Exe
        if ((Test-Path $exe) -and (-not $Force)) {
            Write-Host ("{0,-6} present, skipping (-Force to refresh)" -f $tool.Name)
            continue
        }

        $asset = Get-ReleaseAsset -Repo $tool.Repo
        $work = Join-Path $staging $tool.Name
        New-Item -ItemType Directory -Force -Path $work | Out-Null
        $download = Join-Path $work $asset.Name

        Write-Host ("{0,-6} {1} <- {2}" -f $tool.Name, $asset.Tag, $asset.Name)
        Invoke-WebRequest -Uri $asset.Url -OutFile $download -UseBasicParsing

        if ($asset.Name -match '\.zip$') {
            Expand-Archive -Path $download -DestinationPath $work -Force
            $found = Get-ChildItem -Path $work -Recurse -Filter $tool.Exe |
                     Select-Object -First 1
        }
        else {
            $found = Get-Item $download
        }

        if (-not $found) { throw "downloaded $($asset.Name) but found no $($tool.Exe) inside" }
        Copy-Item -Path $found.FullName -Destination $exe -Force
        Write-Host ("         -> {0}" -f $exe)
    }

    Write-Host ''
    Write-Host 'Versions:'
    foreach ($tool in $repos) {
        $exe = Join-Path $Dest $tool.Exe
        if (Test-Path $exe) {
            $version = & $exe --version 2>&1 | Select-Object -First 1
            Write-Host ("  {0,-6} {1}" -f $tool.Name, $version)
        }
    }
    Write-Host ''
    Write-Host 'Toolchain ready. Next:'
    Write-Host '  python tools/ueinfo.py "D:/Games/SomeGame"'
}
finally {
    if (Test-Path $staging) { Remove-Item -Recurse -Force $staging -ErrorAction SilentlyContinue }
}
