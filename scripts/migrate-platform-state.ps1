#Requires -Version 7.0
<#
.SYNOPSIS
Interactively migrate fresh-install platform state from the local default workspace to its private Azure backend.
.DESCRIPTION
Run only in an approved maintenance window on a private host. See terraform/README.md
for the operator exception, recovery procedure and post-migration handoff.
#>
[CmdletBinding()]
param(
    [ValidatePattern('^[0-9a-fA-F-]{36}$')][string]$Subscription,
    [ValidatePattern('^[a-z0-9]{2,10}$')][string]$Environment = 'dev',
    [ValidatePattern('^[A-Za-z0-9_.()-]+$')][string]$StateResourceGroup = 'rg-tfstate',
    [ValidatePattern('^[a-z0-9]{3,24}$')][string]$StateAccount,
    [ValidatePattern('^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$')][string]$StateContainer,
    [string]$BackupDirectory,
    [switch]$ApproveStateMigration
)

. (Join-Path $PSScriptRoot '../deploy.ps1') -Subscription $Subscription -Environment $Environment `
    -StateResourceGroup $StateResourceGroup -StateAccount $StateAccount -StateContainer $StateContainer

function Get-StateInventory([string]$Json) {
    try { $state = ConvertFrom-Json -InputObject $Json -AsHashtable } catch [System.ArgumentException] {
        throw 'Terraform state is not valid JSON. Inspect it only in protected storage.'
    }
    if ($state -isnot [System.Collections.IDictionary] -or $state.version -ne 4 -or
        -not $state.lineage -or $null -eq $state.serial -or $state.resources -isnot [array]) {
        throw 'Expected a version 4 Terraform state snapshot with a lineage, serial and resource inventory.'
    }
    $entries = @(
        foreach ($resource in $state.resources) {
            foreach ($instance in $resource.instances) {
                ConvertTo-Json -InputObject @($resource.module, $resource.mode, $resource.type, $resource.name, $instance.index_key, $instance.deposed) -Compress
            }
        }
    )
    [pscustomobject]@{
        Lineage = $state.lineage
        Serial = $state.serial
        Entries = @($entries | Sort-Object -CaseSensitive)
    }
}

function Confirm-StateMigration([string]$Target, [string]$BackupPath) {
    if ([Console]::IsInputRedirected) { throw 'State migration requires an interactive terminal.' }
    Write-Host "Recovery copy: $BackupPath"
    (Read-Host "Review the destination $Target. Type 'migrate' to back up and start Terraform's interactive migration") -ceq 'migrate'
}

function Move-PlatformState {
    if (-not $ApproveStateMigration) {
        throw 'Review the platform state migration runbook and obtain owner approval before passing -ApproveStateMigration.'
    }
    if (-not $Subscription -or -not $BackupDirectory) { throw '-Subscription and -BackupDirectory are required.' }
    Assert-BackendSelection
    if (Get-ChildItem Env: | Where-Object Name -Match '^TF_(CLI_ARGS(?:_.*)?|DATA_DIR|WORKSPACE|INPUT|IN_AUTOMATION|LOG(?:_.*)?)$') {
        throw 'Unset Terraform CLI argument, input, automation, workspace, data-directory and logging overrides before migrating.'
    }
    if (Get-ChildItem Env: | Where-Object Name -Like 'ARM_*') {
        throw 'Unset ARM_* overrides and sign in to Azure CLI as the approved operator before migrating.'
    }

    $backupRoot = Get-Item -LiteralPath $BackupDirectory
    if ($backupRoot -isnot [IO.DirectoryInfo]) { throw 'Select an existing protected backup directory.' }
    $relativeBackup = [IO.Path]::GetRelativePath((Split-Path -Parent $platformDir), $backupRoot.FullName)
    if (-not [IO.Path]::IsPathRooted($relativeBackup) -and $relativeBackup -ne '..' -and
        -not $relativeBackup.StartsWith("..$([IO.Path]::DirectorySeparatorChar)")) {
        throw 'The protected backup directory must be outside the checkout.'
    }

    $source = Join-Path $platformDir 'terraform.tfstate'
    if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw 'The platform root has no local terraform.tfstate.' }
    foreach ($path in 'terraform.tfstate.d', '.terraform/terraform.tfstate', '.terraform/environment', '.terraform.tfstate.lock.info', 'backend.tf.json') {
        if (Test-Path -LiteralPath (Join-Path $platformDir $path)) {
            throw "Unexpected platform file or directory: $path. Only unlocked, default-workspace local state without cached backend metadata can be migrated. See the runbook."
        }
    }
    $backend = Join-Path $platformDir 'backend.tf'
    $backendStub = "terraform {`n  backend `"azurerm`" {}`n}`n"
    if ((Test-Path -LiteralPath $backend) -and
        ((Get-Content -LiteralPath $backend) -join "`n").Trim() -cne $backendStub.Trim()) {
        throw 'Existing platform backend.tf differs from the generated Azure backend stub.'
    }
    $key = "ai-foundry/$Environment.tfstate"
    $config = Join-Path $platformDir 'backend.hcl'
    Assert-BackendConfig $config $key
    $backup = Join-Path $backupRoot.FullName "platform-$Environment-$([guid]::NewGuid().ToString('N')).tfstate"
    $target = "$Subscription/$StateResourceGroup/$StateAccount/$StateContainer/$key"
    if (-not (Confirm-StateMigration $target $backup)) { throw 'State migration was not approved.' }

    $account = Get-StateAccount
    if (-not (Test-PrivateHost "$account.blob.core.windows.net")) {
        throw 'The state account does not resolve privately from this host. Do not open public access.'
    }
    $exists = Get-Native 'az' @('storage', 'blob', 'exists', '--account-name', $account, '--blob-endpoint',
        "https://$account.blob.core.windows.net", '--container-name', $StateContainer, '--name', $key,
        '--subscription', $Subscription, '--auth-mode', 'login', '--query', 'exists', '--output', 'tsv', '--only-show-errors')
    if ($exists -cne 'false') { throw 'Could not confirm an empty destination. Never migrate over an existing platform state blob.' }

    $sourceHash = (Get-FileHash -LiteralPath $source).Hash
    Copy-Item -LiteralPath $source -Destination $backup
    if ($sourceHash -ne (Get-FileHash -LiteralPath $backup).Hash -or $sourceHash -ne (Get-FileHash -LiteralPath $source).Hash) {
        throw "The recovery copy could not be verified or local state changed. Stop and inspect $backup privately."
    }
    $before = Get-StateInventory (Get-Content -LiteralPath $backup -Raw)
    if (-not ($before.Entries -cmatch ',\"managed\",\"azurerm_resource_group\",\"this\",')) {
        throw "Local state does not contain the platform resource group. Recovery copy retained at $backup."
    }

    Write-NewFile $config (New-BackendHcl $account $key)
    Write-NewFile $backend $backendStub
    try {
        Invoke-Native $TerraformCommand @("-chdir=$platformDir", 'init', '-migrate-state', '-backend-config=backend.hcl', '-input=true')
        $after = Get-StateInventory (Get-Native $TerraformCommand @("-chdir=$platformDir", 'state', 'pull'))
        if ($after.Lineage -cne $before.Lineage -or $after.Serial -lt $before.Serial -or
            $after.Entries.Count -ne $before.Entries.Count -or ($after.Entries -join "`n") -cne ($before.Entries -join "`n")) {
            throw "Remote state did not match local lineage, serial or resource inventory (local: $($before.Entries.Count); remote: $($after.Entries.Count))."
        }
    } catch {
        throw "Migration could not be verified. Retain $backup and all working files. Do not rerun or deploy; follow the recovery runbook. $($_.Exception.Message)"
    }
    Write-Host "Verified $($after.Entries.Count) resource instances at $target. Keep $backup; archive remaining local state files as described in the runbook."
}

if ($MyInvocation.InvocationName -ne '.') { Move-PlatformState }
