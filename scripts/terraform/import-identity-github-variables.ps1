<#
.SYNOPSIS
Print, or run, the terraform import commands for the GitHub environment variables in terraform/identity.
.DESCRIPTION
Use this when the lab-deploy and library-recording environments already hold variables
(for example from an old tenant). Without an import, the first apply fails with
409 "already exists" on each github_actions_environment_variable.

The variable names are read from terraform/identity/github.tf, so the list cannot drift.
By default the script only prints the commands. With -Run it runs them in
terraform/identity and skips variables that are already in state. Imports change
Terraform state only. Run it where you run `terraform apply` for this root, after
`terraform init`, with GITHUB_TOKEN set for this shell.
.EXAMPLE
./scripts/terraform/import-identity-github-variables.ps1
.EXAMPLE
./scripts/terraform/import-identity-github-variables.ps1 -SkipRecording -Run
#>
#Requires -Version 7.3
[CmdletBinding()]
param(
    [string]$Repository = 'foundry-agent-accelerator',
    [string]$DeployEnvironment = 'lab-deploy',
    [string]$RecordingEnvironment = 'library-recording',
    [string]$VarFile = 'dev.tfvars',
    [string]$TerraformCommand = 'terraform',
    [switch]$SkipRecording,
    [switch]$Run
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$identityDirectory = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../terraform/identity')).Path
$githubText = Get-Content -LiteralPath (Join-Path $identityDirectory 'github.tf') -Raw
# The import id uses the repository name only, not owner/name.
$repositoryName = ($Repository -split '/')[-1]

function Get-VariableName([string]$Label) {
    $block = [regex]::Match($githubText, "(?s)resource\s+""github_actions_environment_variable""\s+""$Label""\s*\{(?<body>.*?)\r?\n\}")
    if (-not $block.Success) { throw "Cannot find github_actions_environment_variable.$Label in github.tf." }
    $names = @([regex]::Matches($block.Groups['body'].Value, '(?m)^\s+([A-Z][A-Z0-9_]*)\s*=') | ForEach-Object { $_.Groups[1].Value })
    if ($names.Count -eq 0) { throw "Found no variable names for github_actions_environment_variable.$Label in github.tf." }
    return $names
}

$targets = @(@{ Label = 'deploy'; Environment = $DeployEnvironment })
if (-not $SkipRecording) { $targets += @{ Label = 'recording'; Environment = $RecordingEnvironment } }

$imports = foreach ($target in $targets) {
    foreach ($name in Get-VariableName $target.Label) {
        [pscustomobject]@{
            Address = 'github_actions_environment_variable.{0}["{1}"]' -f $target.Label, $name
            Id      = '{0}:{1}:{2}' -f $repositoryName, $target.Environment, $name
        }
    }
}

if (-not $Run) {
    "# Run these from terraform/identity, after terraform init."
    foreach ($import in $imports) {
        "{0} import -var-file={1} '{2}' '{3}'" -f $TerraformCommand, $VarFile, $import.Address, $import.Id
    }
    return
}

if (-not $env:GITHUB_TOKEN) { throw 'Set GITHUB_TOKEN for this shell first (for example: $env:GITHUB_TOKEN = gh auth token).' }

Push-Location -LiteralPath $identityDirectory
try {
    $inState = @(& $TerraformCommand state list)
    if ($LASTEXITCODE -ne 0) { throw 'terraform state list failed. Run terraform init first.' }
    foreach ($import in $imports) {
        if ($inState -ccontains $import.Address) {
            Write-Output "Already in state: $($import.Address)"
            continue
        }
        & $TerraformCommand import "-var-file=$VarFile" $import.Address $import.Id
        if ($LASTEXITCODE -ne 0) { throw "Import failed for $($import.Id)." }
    }
} finally {
    Pop-Location
}
Write-Output 'Done. Run terraform plan next; it should show only value changes for these variables.'
