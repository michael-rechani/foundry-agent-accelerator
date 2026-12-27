#Requires -Version 7.0
<#
.SYNOPSIS
Installs Terraform 1.16.x for this repo without administrator rights, or reports which tools you have.

.DESCRIPTION
Every Terraform root in this repo requires ~> 1.16.4, but winget and most package managers now
install 1.17.x, which those roots reject. This script downloads the 1.16 release you choose from
releases.hashicorp.com, checks it against HashiCorp's published SHA256SUMS file, and unpacks it
into a per-user folder. It never changes PATH, the registry or a system folder, and running it
again for the same version changes nothing.

-Check only reports the tools found on PATH. It installs and changes nothing.

Use -WhatIf to see what would be downloaded and where, without downloading anything.
docs/tool-versions.md explains which tools each task needs.

.EXAMPLE
./scripts/install-tools.ps1 -WhatIf

.EXAMPLE
./scripts/install-tools.ps1

.EXAMPLE
./scripts/install-tools.ps1 -Check
#>
[CmdletBinding(SupportsShouldProcess)]
param(
    [ValidatePattern('^1\.16\.([4-9]|[1-9][0-9]+)$')][string]$TerraformVersion = '1.16.4',
    [string]$InstallRoot = (Join-Path $HOME '.foundry-agent-lab/tools'),
    [switch]$Check
)
$ErrorActionPreference = 'Stop'

function Get-TerraformPlatform(
    [string]$Architecture = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture,
    [string]$OperatingSystem = $(if ($IsWindows) { 'windows' } elseif ($IsMacOS) { 'darwin' } elseif ($IsLinux) { 'linux' })
) {
    $arch = switch ($Architecture) {
        'X64' { 'amd64' }
        'Arm64' { 'arm64' }
        default { throw "Unsupported CPU architecture: $_" }
    }
    $os = $OperatingSystem
    if (-not $os) { throw 'Unsupported operating system.' }
    # Some providers have no windows_arm64 build. Windows on Arm runs the amd64 Terraform under emulation.
    if ($os -eq 'windows') { $arch = 'amd64' }
    "${os}_${arch}"
}

# A SHA256SUMS line is "<hash>  <file name>"; a leading * on the name marks binary mode.
function Get-ExpectedHash([string[]]$SumsLines, [string]$FileName) {
    foreach ($line in $SumsLines) {
        $parts = @($line.Trim() -split '\s+')
        if ($parts.Count -eq 2 -and $parts[1].TrimStart('*') -eq $FileName) { return $parts[0].ToLowerInvariant() }
    }
    throw "HashiCorp's checksum file has no entry for $FileName."
}

function Test-TerraformPin([string]$Version) {
    $Version -match '^1\.16\.(\d+)$' -and [int]$Matches[1] -ge 4
}

function Get-TerraformVersionOf([string]$Path) {
    (& $Path version -json | ConvertFrom-Json).terraform_version
}

# The CPU a Windows .exe was built for, from its PE header: 0x8664 is x64 and 0xAA64 is Arm64.
function Test-WindowsArm64Binary([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    try {
        $reader = [IO.BinaryReader]::new($stream)
        if ($stream.Length -lt 64 -or $reader.ReadUInt16() -ne 0x5A4D) { return $false }
        $stream.Position = 0x3C
        $header = $reader.ReadUInt32()
        if ($header + 6 -gt $stream.Length) { return $false }
        $stream.Position = $header + 4
        $reader.ReadUInt16() -eq 0xAA64
    } finally { $stream.Dispose() }
}

function Get-ToolReport {
    $tools = @(
        @{ Name = 'Terraform'; Command = 'terraform'; Arguments = @('version', '-json'); Needed = 'deploying (1.16.4 or a later 1.16 patch only)' }
        @{ Name = 'PowerShell 7'; Command = 'pwsh'; Arguments = @('-NoProfile', '-Command', '$PSVersionTable.PSVersion.ToString()'); Needed = 'deploy.ps1 and the repo scripts' }
        @{ Name = 'Azure CLI'; Command = 'az'; Arguments = @('--version'); Needed = 'deploying (signs in, checks quota and providers)' }
        @{ Name = 'Python'; Command = 'python'; Arguments = @('--version'); Needed = 'local preview, the verify and agents stages' }
        @{ Name = 'Node.js'; Command = 'node'; Arguments = @('--version'); Needed = 'local preview (frontend build)' }
        @{ Name = 'Docker'; Command = 'docker'; Arguments = @('--version'); Needed = 'only the image stage' }
        @{ Name = 'GitHub CLI'; Command = 'gh'; Arguments = @('--version'); Needed = 'only the identity stage (or set GITHUB_TOKEN)' }
    )
    foreach ($tool in $tools) {
        $found = Get-Command $tool.Command -ErrorAction SilentlyContinue | Select-Object -First 1
        $version = ''
        $status = 'not found'
        if ($found) {
            try {
                $output = (& $found.Source @($tool.Arguments) 2>&1 | Out-String)
                if ($tool.Command -eq 'terraform') {
                    $version = ($output | ConvertFrom-Json).terraform_version
                    $status = if (Test-TerraformPin $version) { 'ok' } else { 'WRONG VERSION' }
                } else {
                    $version = if ($output -match '\d+\.\d+(\.\d+)?') { $Matches[0] } else { 'unknown' }
                    $status = 'found'
                }
            } catch { $status = 'found, version unreadable' }
        }
        [pscustomobject]@{ Tool = $tool.Name; Status = $status; Version = $version; 'Needed for' = $tool.Needed }
    }
}

function Install-Terraform {
    $platform = Get-TerraformPlatform
    $target = Join-Path $InstallRoot "terraform/$TerraformVersion"
    $exe = Join-Path $target ($IsWindows ? 'terraform.exe' : 'terraform')
    if (Test-Path -LiteralPath $exe -PathType Leaf) {
        if ($IsWindows -and (Test-WindowsArm64Binary $exe)) {
            throw "$exe is the Arm64 build, which can't install every provider this repo uses. Remove that folder and run this script again to get the amd64 build."
        }
        if ((Get-TerraformVersionOf $exe) -eq $TerraformVersion) {
            Write-Host "Terraform $TerraformVersion is already installed at $exe. Nothing to do."
            return $exe
        }
        throw "$exe exists but is not Terraform $TerraformVersion. Remove that folder and run this script again."
    }

    $zip = "terraform_${TerraformVersion}_$platform.zip"
    $base = "https://releases.hashicorp.com/terraform/$TerraformVersion"
    if (-not $PSCmdlet.ShouldProcess($exe, "Download $zip from $base, check its SHA256 and unpack it")) { return }

    $work = Join-Path ([IO.Path]::GetTempPath()) ('install-terraform-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $work | Out-Null
    try {
        $zipPath = Join-Path $work $zip
        $sumsPath = Join-Path $work "terraform_${TerraformVersion}_SHA256SUMS"
        Invoke-WebRequest "$base/$zip" -OutFile $zipPath
        Invoke-WebRequest "$base/terraform_${TerraformVersion}_SHA256SUMS" -OutFile $sumsPath
        $expected = Get-ExpectedHash @(Get-Content -LiteralPath $sumsPath) $zip
        $actual = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $expected) { throw "Checksum for $zip does not match HashiCorp's SHA256SUMS. Nothing was installed. Download again, and do not use that file." }

        $unpacked = Join-Path $work 'unpacked'
        Expand-Archive -LiteralPath $zipPath -DestinationPath $unpacked
        New-Item -ItemType Directory -Path $target -Force | Out-Null
        Move-Item -LiteralPath (Join-Path $unpacked (Split-Path -Leaf $exe)) -Destination $exe
        if (-not $IsWindows) { & chmod +x $exe }
        $found = Get-TerraformVersionOf $exe
        if ($found -ne $TerraformVersion) { throw "Installed file reports Terraform $found, not $TerraformVersion." }
    } finally {
        Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
    }
    Write-Host "Installed Terraform $TerraformVersion at $exe (SHA256 checked)."
    $exe
}

# Dot-sourcing loads only the functions, so tests can call them.
if ($MyInvocation.InvocationName -eq '.') { return }

if ($Check) {
    Get-ToolReport | Format-Table -AutoSize -Wrap
    Write-Host 'Reading the docs, offline tests and the local preview need no Azure sign-in. See docs/tool-versions.md for what each task needs.'
    return
}

$installed = Install-Terraform
if ($installed) {
    $folder = Split-Path -Parent $installed
    Write-Host ''
    Write-Host 'This script did not change PATH. To use this Terraform:'
    Write-Host "  This PowerShell session:  `$env:PATH = '$folder' + [IO.Path]::PathSeparator + `$env:PATH"
    Write-Host "  Python Terraform tests:   `$env:TERRAFORM_BIN = '$installed'"
    Write-Host "  deploy.ps1 only:          -TerraformCommand '$installed'"
    Write-Host 'Then run: terraform version'
}
