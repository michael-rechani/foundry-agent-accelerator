#Requires -Version 7.0
<#
.SYNOPSIS
Writes ignored low-cost inputs for an operator-confirmed NEW installation only.
.DESCRIPTION
No Azure, Terraform, state reads, builds, or deployment. Local absence is not proof
that a remote installation is new: the operator must confirm ownership separately.
Retain bootstrap inputs/state in their original working copy. After separately
approved bootstrap, prepare this profile in another clean checkout using the
reviewed DNS zone ID; existing bootstrap artifacts are intentionally rejected.
By default this profile keeps Terraform's 17-model cost-capped Model Router enabled
exclusively ($0 idle cost, model_deployment = null, with agent_creation_model = null
inheriting model-router from platform_state) and deploys no standalone fixed model.
Pass -DisableModelRouter only to disable Model Router and pin gpt-4.1-mini.
The Lab gets Microsoft Entra sign-in: pass the app registration's -EntraTenantId and
-EntraClientId (docs/lab-deployment.md#create-the-sign-in-app-registration). -NoSignIn writes
a Lab without sign-in instead, where everyone who can reach it shares saved chats.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F-]{36}$')][string]$Subscription,
    [Parameter(Mandatory)][ValidatePattern('^[a-z0-9]{3,24}$')][string]$StateAccount,
    [Parameter(Mandatory)][ValidatePattern('^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$')][string]$StateContainer,
    [Parameter(Mandatory)][ValidatePattern('^[A-Za-z0-9_.()-]+$')][string]$StateResourceGroup,
    [Parameter(Mandatory)][string]$BlobPrivateDnsZoneId,
    [Parameter(Mandatory)][ValidateRange(1, 1000000)][decimal]$MonthlyBudget,
    [Parameter(Mandatory)][ValidatePattern('^[^\s@]+@[^\s@]+\.[^\s@]+$')][string]$BudgetRecipient,
    [Parameter(Mandatory)][ValidatePattern('^\d{4}-(0[1-9]|1[0-2])-01T00:00:00Z$')][string]$BudgetStartDate,
    [ValidateSet('LowCost')][string]$Profile = 'LowCost',
    [ValidateSet('westus3', 'northcentralus', 'southcentralus', 'westus')][string]$Location = 'westus3',
    [ValidatePattern('^[a-z0-9][a-z0-9-]{1,5}[a-z0-9]$')][string]$BaseName = 'aifnd',
    [ValidateSet('dev', 'test', 'stage', 'prod')][string]$Environment = 'dev',
    [ValidateRange(1, 1000000)][int]$ModelCapacity = 1,
    # Required: the deployment operator's Entra object ID (az ad signed-in-user show --query id -o tsv). Terraform
    # grants it Foundry User on the project (terraform/agent-access.tf); pinning it keeps that grant when the caller changes.
    [ValidatePattern('^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')][string]$DeploymentPrincipalId,
    [switch]$DisableModelRouter,
    # Microsoft Entra sign-in for the Lab (on unless -NoSignIn): the tenant and the existing app registration's client ID.
    [ValidatePattern('^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')][string]$EntraTenantId,
    [ValidatePattern('^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')][string]$EntraClientId,
    [switch]$NoSignIn,
    [switch]$ConfirmNewInstallation
)
$ErrorActionPreference = 'Stop'

function New-FreshInstallInputs([string]$Root = (Split-Path $PSScriptRoot -Parent)) {
    if (-not $ConfirmNewInstallation) { throw 'Confirm a new installation and unused backend keys with -ConfirmNewInstallation. Never use this profile to resize or adopt an existing installation.' }
    if ($StateContainer -match '--') { throw 'StateContainer cannot contain consecutive hyphens.' }
    if (-not $DeploymentPrincipalId) {
        throw ('Pass -DeploymentPrincipalId with the deployment operator''s Entra object ID (az ad signed-in-user show --query id -o tsv). ' +
            'The platform grants it Foundry User on the project, and the plan fails without it.')
    }
    foreach ($guid in @{ DeploymentPrincipalId = $DeploymentPrincipalId; EntraTenantId = $EntraTenantId; EntraClientId = $EntraClientId }.GetEnumerator()) {
        if ($guid.Value -match '^0{8}-0{4}-0{4}-0{4}-0{12}$') { throw "-$($guid.Key) is the all-zero placeholder GUID. Pass the real ID." }
    }
    if ($NoSignIn -and ($EntraTenantId -or $EntraClientId)) { throw 'Pass either -NoSignIn or the Entra app registration IDs, not both.' }
    if (-not $NoSignIn -and -not ($EntraTenantId -and $EntraClientId)) {
        throw ('The Lab uses Microsoft Entra sign-in. Pass -EntraTenantId and -EntraClientId of its app registration ' +
            '(docs/lab-deployment.md#create-the-sign-in-app-registration), or -NoSignIn for a Lab where everyone who can reach it shares saved chats.')
    }
    if ($BlobPrivateDnsZoneId -notmatch "^/subscriptions/$([regex]::Escape($Subscription))/resourceGroups/[^/]+/providers/Microsoft.Network/privateDnsZones/privatelink\.blob\.core\.windows\.net$") {
        throw 'Supply the reviewed bootstrap-owned blob private DNS zone ID in the selected subscription.'
    }
    $platform = Join-Path $Root 'terraform'
    $lab = Join-Path $Root 'workbench/infra'
    foreach ($directory in @($platform, $lab, (Join-Path $platform 'bootstrap'), (Join-Path $platform 'runner'), (Join-Path $platform 'identity'))) {
        $existing = @(Get-ChildItem -LiteralPath $directory -Force | Where-Object {
                $_.Name -eq '.terraform' -or $_.Name -like '*.tfvars' -or $_.Name -like '*.tfvars.json' -or
                $_.Name -like '*.tfstate*' -or $_.Name -like '*backend.hcl' -or $_.Name -eq 'backend.tf' -or $_.Name -eq 'backend.tf.json'
            })
        if ($existing.Count) { throw "Existing installation artifacts in $directory. Nothing was written; preserve all inputs and state." }
    }
    if (Get-ChildItem Env: | Where-Object { $_.Name -like 'TF_VAR_*' -or $_.Name -like 'TF_CLI_ARGS*' }) {
        throw 'Terraform environment overrides are present. Resolve them before preparing a fresh installation.'
    }
    $registry = & {
        param($helper, $sub, $base, $envName)
        . $helper -Subscription $sub
        Get-RegistryName $sub $base $envName
    } (Join-Path $Root 'deploy.ps1') $Subscription $BaseName $Environment
    $platformInputs = [ordered]@{
        subscription_id = $Subscription
        location = $Location
        # Both default to westus3, not to location. API Management must share the management network's region.
        jumpbox_location = $Location
        api_management_location = $Location
        base_name = $BaseName
        environment = $Environment
        blob_private_dns_zone_id = $BlobPrivateDnsZoneId
        ai_search_sku = 'basic'
        ai_search_replica_count = 1
        model_deployment = if ($DisableModelRouter) {
            @{
                deployment_name = 'gpt-4.1-mini'
                format = 'OpenAI'
                name = 'gpt-4.1-mini'
                version = '2025-04-14'
                sku_name = 'GlobalStandard'
                capacity = $ModelCapacity
            }
        } else {
            $null
        }
        additional_model_deployments = @{}
        # Recommended hardening for new installs (terraform/README.md, "Hardening options").
        log_analytics_daily_quota_gb = 1
        enable_jumpbox_subnet_nsg = $true
        enable_private_endpoints_subnet_nsg = $true
        enable_agent_services_subnet_nsg = $true
    }
    if ($DisableModelRouter) {
        $platformInputs['model_router_deployment'] = $null
    }
    if ($DeploymentPrincipalId) {
        $platformInputs['deployment_principal_id'] = $DeploymentPrincipalId.ToLowerInvariant()
    }
    $labInputs = [ordered]@{
        subscription_id = $Subscription
        registry_name = $registry
        agent_creation_enabled = $false
        agent_creation_model = if ($DisableModelRouter) { 'gpt-4.1-mini' } else { $null }
        model_limits = @{}
        entra_auth_enabled = -not $NoSignIn
        platform_state = @{
            subscription_id = $Subscription
            resource_group_name = $StateResourceGroup
            storage_account_name = $StateAccount
            container_name = $StateContainer
            key = "ai-foundry/$Environment.tfstate"
        }
        lab_budget = @{
            amount = $MonthlyBudget
            start_date = $BudgetStartDate
            contact_emails = @($BudgetRecipient)
        }
    }
    if (-not $NoSignIn) {
        $labInputs['entra_auth_tenant_id'] = $EntraTenantId
        $labInputs['entra_auth_client_id'] = $EntraClientId
    }
    # CreateNew prevents an unexpected concurrent writer from being overwritten.
    foreach ($entry in @(
            @{ Path = (Join-Path $platform 'terraform.tfvars.json'); Inputs = $platformInputs },
            @{ Path = (Join-Path $lab 'dev.tfvars.json'); Inputs = $labInputs })) {
        $stream = [IO.File]::Open($entry.Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes(($entry.Inputs | ConvertTo-Json -Depth 10) + "`n")
            $stream.Write($bytes, 0, $bytes.Length)
        } finally { $stream.Dispose() }
    }
    Write-Host 'Prepared ignored LowCost inputs only. No Azure operations or state access occurred. Review both files before use.'
    if ($NoSignIn) { Write-Warning 'The Lab has no sign-in: everyone who can reach it shares saved chats. Use sample data only.' }
    Write-Warning 'The monthly budget alerts on the shared platform/Lab resource group only; it is NOT a spending cap and excludes separate runner/backend groups. Availability, permissions, private access, and demo publication remain unverified.'
}

if ($MyInvocation.InvocationName -eq '.') { return }
New-FreshInstallInputs
