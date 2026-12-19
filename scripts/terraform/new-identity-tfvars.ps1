<#
.SYNOPSIS
Generate terraform/identity/dev.tfvars from the signed-in Azure CLI session.
.DESCRIPTION
dev.tfvars is ignored by git, so each person builds their own. This script reads the
subscription and the Lab, runner and Foundry resource names with read-only `az` calls
(account show, group list, resource list), plus the GitHub repository from the local git
remote. It never writes to Azure and never writes a secret.

Values it cannot find are written as commented placeholders and listed at the end, so you
know what to fill in by hand. It will not overwrite an existing file unless you pass -Force.

Names are written directly, so Terraform does not need to read the other roots' state.
That also works when the state account is private and this machine cannot reach it.
.EXAMPLE
./scripts/terraform/new-identity-tfvars.ps1
.EXAMPLE
./scripts/terraform/new-identity-tfvars.ps1 -ResourceGroup '<lab-resource-group>' -RunnerResourceGroup '<runner-resource-group>' -Force
#>
#Requires -Version 7.0
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$OutFile = (Join-Path $PSScriptRoot '../../terraform/identity/dev.tfvars'),
    [guid]$SubscriptionId,
    [string]$ResourceGroup,
    [string]$RunnerResourceGroup,
    [string]$FoundryResourceGroup,
    [string]$FoundryProjectName,
    [string]$GitHubRepository,
    [switch]$SkipRecording,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$OutFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutFile)
if ((Test-Path -LiteralPath $OutFile) -and -not $Force) {
    throw "$OutFile already exists. Pass -Force to replace it."
}

function Invoke-AzJson([string[]]$Arguments) {
    $subscriptionArguments = if ($script:subscription) { @('--subscription', $script:subscription) } else { @() }
    $result = & az @Arguments @subscriptionArguments --output json --only-show-errors
    if ($LASTEXITCODE -ne 0) { throw "Azure CLI failed: az $($Arguments[0..1] -join ' ')." }
    if (-not $result) { return @() }
    return @($result -join "`n" | ConvertFrom-Json)
}

function Get-Tag($Resource, [string]$Key) {
    $tag = if ($Resource.tags) { $Resource.tags.PSObject.Properties[$Key] } else { $null }
    return $(if ($tag) { $tag.Value } else { $null })
}

$undiscovered = [System.Collections.Generic.List[string]]::new()
$lines = [System.Collections.Generic.List[string]]::new()

# Writes the value, or a commented placeholder when it is unknown.
function Add-Setting([string]$Name, $Value, [string]$Placeholder, [string]$Reason) {
    if ($Value) {
        $lines.Add("$Name = ""$Value""")
    } else {
        $lines.Add("# $Name = ""$Placeholder""")
        $undiscovered.Add("$Name - $Reason")
    }
}

function Select-OnlyOne([string]$Name, [object[]]$Candidates, [string]$Where) {
    $found = @($Candidates | Where-Object { $_ })
    if ($found.Count -eq 1) { return $found[0].name }
    $script:lookupFailures[$Name] = if ($found.Count -eq 0) { "none found $Where" } else { "several found ($($found.name -join ', ')); set it yourself" }
    return $null
}

function Find-Resource([string]$Group, [string]$Type) {
    if (-not $Group) { return @() }
    return @(Invoke-AzJson @('resource', 'list', '--resource-group', $Group, '--resource-type', $Type))
}

# Prefer the Lab's own resources when a group holds more than one of a type.
function Select-Lab([object[]]$Candidates) {
    $found = @($Candidates | Where-Object { $_ })
    if ($found.Count -le 1) { return $found }
    $tagged = @($found | Where-Object { (Get-Tag $_ 'workload') -eq 'foundry-workbench' })
    return $(if ($tagged.Count -eq 1) { $tagged } else { $found })
}

function Find-GroupByTag([string]$Workload) {
    $names = @(Invoke-AzJson @('group', 'list', '--tag', "workload=$Workload", '--query', '[].name'))
    if ($names.Count -eq 1) { return $names[0] }
    $script:lookupFailures["group:$Workload"] = if ($names.Count -eq 0) { "no resource group is tagged workload=$Workload" } else { "several resource groups are tagged workload=$Workload ($($names -join ', '))" }
    return $null
}

$script:subscription = if ($PSBoundParameters.ContainsKey('SubscriptionId')) { "$SubscriptionId" } else { $null }
$script:lookupFailures = @{}

$account = (Invoke-AzJson @('account', 'show'))[0]
if (-not $account) { throw 'Sign in first with az login.' }
$script:subscription = $account.id
Write-Output "Azure subscription: $($account.name). Tenant: $($account.tenantId). Check these are the ones you mean."

if (-not $ResourceGroup) { $ResourceGroup = Find-GroupByTag 'azure-ai-foundry' }
if (-not $RunnerResourceGroup) { $RunnerResourceGroup = Find-GroupByTag 'github-actions-runner' }
if (-not $FoundryResourceGroup) { $FoundryResourceGroup = $ResourceGroup }

$labWhere = if ($ResourceGroup) { "in $ResourceGroup" } else { 'because the Lab resource group is unknown' }
$runnerWhere = if ($RunnerResourceGroup) { "in $RunnerResourceGroup" } else { 'because the runner resource group is unknown' }
$foundryWhere = if ($FoundryResourceGroup) { "in $FoundryResourceGroup" } else { 'because the Foundry resource group is unknown' }

$registry = Select-OnlyOne 'registry_name' (Select-Lab (Find-Resource $ResourceGroup 'Microsoft.ContainerRegistry/registries')) $labWhere
$containerApp = Select-OnlyOne 'container_app_name' (Select-Lab (Find-Resource $ResourceGroup 'Microsoft.App/containerApps')) $labWhere
$identity = Select-OnlyOne 'managed_identity_name' (Select-Lab (Find-Resource $ResourceGroup 'Microsoft.ManagedIdentity/userAssignedIdentities')) $labWhere
$runnerVm = Select-OnlyOne 'runner_vm_name' (Find-Resource $RunnerResourceGroup 'Microsoft.Compute/virtualMachines') $runnerWhere

$foundryAccount = $null
$projectEndpoint = $null
if (-not $SkipRecording) {
    $accounts = @(Find-Resource $FoundryResourceGroup 'Microsoft.CognitiveServices/accounts')
    $aiServices = @($accounts | Where-Object { $_.kind -eq 'AIServices' })
    $foundryAccount = Select-OnlyOne 'foundry_account_name' $(if ($aiServices.Count) { $aiServices } else { $accounts }) $foundryWhere
    if ($foundryAccount) {
        if (-not $FoundryProjectName) {
            $projects = @(Find-Resource $FoundryResourceGroup 'Microsoft.CognitiveServices/accounts/projects' |
                Where-Object { $_.name -like "$foundryAccount/*" } |
                ForEach-Object { [pscustomobject]@{ name = ($_.name -split '/')[-1] } })
            $FoundryProjectName = Select-OnlyOne 'foundry_project_endpoint' $projects "under $foundryAccount"
        }
        if ($FoundryProjectName) { $projectEndpoint = "https://$foundryAccount.services.ai.azure.com/api/projects/$FoundryProjectName" }
    } else {
        $script:lookupFailures['foundry_project_endpoint'] = 'needs the Foundry account first'
    }
}

if (-not $GitHubRepository -and (Get-Command git -ErrorAction SilentlyContinue)) {
    $remote = & git -C $PSScriptRoot remote get-url origin 2>$null
    if ($LASTEXITCODE -eq 0 -and "$remote" -match 'github\.com[:/](?<repo>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(\.git)?/?$') { $GitHubRepository = $Matches['repo'] }
}
$ownerType = $null
if ($GitHubRepository -and (Get-Command gh -ErrorAction SilentlyContinue)) {
    $type = & gh api "users/$(($GitHubRepository -split '/')[0])" --jq .type 2>$null
    if ($LASTEXITCODE -eq 0) { $ownerType = switch ("$type") { 'Organization' { 'organization' } 'User' { 'user' } } }
}

$lines.Add('# Generated by scripts/terraform/new-identity-tfvars.ps1 from read-only az calls. Review before use.')
$lines.Add('# This file is ignored by git. Do not commit it.')
Add-Setting 'subscription_id' $account.id '<subscription-id>' 'sign in with az login'
Add-Setting 'github_repository' $GitHubRepository '<owner>/<repository>' 'no GitHub remote named origin'
if ($ownerType -eq 'organization') {
    $lines.Add('github_owner_type = "organization"')
} elseif ($ownerType -eq 'user') {
    $lines.Add('# github_owner_type = "organization"   # the owner is a user, so keep the default')
} else {
    $lines.Add('# github_owner_type = "organization"')
    $undiscovered.Add('github_owner_type - could not look up the owner; set it to organization if the repository belongs to one')
}
if ($SkipRecording) {
    $lines.Add('enable_library_recording = false')
} else {
    # Reviewers decide who may approve billable recording runs, so this is never filled in.
    $lines.Add('# recording_reviewer_user_ids = [<numeric-github-user-id>]   # gh api user --jq .id')
    $undiscovered.Add('recording_reviewer_user_ids - choose who approves library recording (gh api user --jq .id), or rerun with -SkipRecording')
}
Add-Setting 'resource_group_name' $ResourceGroup '<lab-resource-group>' $script:lookupFailures['group:azure-ai-foundry']
Add-Setting 'registry_name' $registry '<lab-registry-name>' $script:lookupFailures['registry_name']
Add-Setting 'container_app_name' $containerApp '<lab-container-app-name>' $script:lookupFailures['container_app_name']
Add-Setting 'managed_identity_name' $identity '<lab-managed-identity-name>' $script:lookupFailures['managed_identity_name']
Add-Setting 'runner_resource_group_name' $RunnerResourceGroup '<runner-resource-group>' $script:lookupFailures['group:github-actions-runner']
Add-Setting 'runner_vm_name' $runnerVm '<runner-vm-name>' $script:lookupFailures['runner_vm_name']
if (-not $SkipRecording) {
    Add-Setting 'foundry_resource_group_name' $FoundryResourceGroup '<foundry-resource-group>' 'pass -FoundryResourceGroup or -ResourceGroup'
    Add-Setting 'foundry_account_name' $foundryAccount '<foundry-account-name>' $script:lookupFailures['foundry_account_name']
    Add-Setting 'foundry_project_endpoint' $projectEndpoint 'https://<foundry-account>.services.ai.azure.com/api/projects/<project>' $script:lookupFailures['foundry_project_endpoint']
}

if ($PSCmdlet.ShouldProcess($OutFile, 'Write dev.tfvars')) {
    Set-Content -LiteralPath $OutFile -Value $lines -Encoding utf8NoBOM
    Write-Output "Wrote $OutFile"
}
if ($undiscovered.Count) {
    Write-Warning "Could not discover these values. Edit the commented lines in $OutFile and fill them in:"
    $undiscovered | ForEach-Object { Write-Warning "  $_" }
} else {
    Write-Output 'Every value was found.'
}
