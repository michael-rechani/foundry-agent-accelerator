#Requires -Version 7.0
<#
.SYNOPSIS
Read-only check that a new Azure subscription and your sign-in are ready for a fresh install.

.DESCRIPTION
Run it first, before the state backend and before any inputs exist. It only reads: it lists your
role assignments, provider registrations, regions and quota, and reads your Microsoft Entra
directory roles. It registers nothing, assigns nothing and deploys nothing.

Each check prints PASS, WARN or FAIL with the fix. The script exits 1 when any check fails.
After you prepare the inputs, deploy.ps1 -Stage preflight checks the exact model quota they ask for.

What it can't check: Azure Policy that denies an action your roles allow, Container Apps,
AI Search and Cosmos DB capacity, private networking, and roles that are only PIM-eligible
(activate them first; eligible roles aren't listed as assignments).

.EXAMPLE
./scripts/check-subscription.ps1 -Subscription 00000000-0000-0000-0000-000000000000
./scripts/check-subscription.ps1 -Subscription 00000000-0000-0000-0000-000000000000 -Location northcentralus -Json
#>
[CmdletBinding()]
param(
    [ValidatePattern('^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')][string]$Subscription,
    [string]$Location = 'westus3',
    # The Lab without Microsoft Entra sign-in: the app-registration check is skipped. Not recommended.
    [switch]$NoSignIn,
    [switch]$Json,
    [string]$TerraformCommand = 'terraform'
)
$ErrorActionPreference = 'Stop'
$repositoryRoot = Split-Path $PSScriptRoot -Parent

# Azure resource types the default fresh install creates, by provider. Front Door, API Management
# and the jumpbox are opt-in, so their providers are not required here.
$serviceTypes = [ordered]@{
    'Microsoft.CognitiveServices' = 'accounts'
    'Microsoft.App'               = 'managedEnvironments'
    'Microsoft.Search'            = 'searchServices'
    'Microsoft.DocumentDB'        = 'databaseAccounts'
    'Microsoft.ContainerRegistry' = 'registries'
    'Microsoft.KeyVault'          = 'vaults'
}
# The Lab's monthly budget alert (on in the fresh-install profile) is a Microsoft.Consumption resource.
$budgetProvider = 'Microsoft.Consumption'
$appRegistrationRoles = @('Global Administrator', 'Application Administrator', 'Cloud Application Administrator', 'Application Developer')

function Get-AzJson([string[]]$Arguments) {
    # Read-only az calls only. Returns $null when the call fails.
    $output = & az @Arguments --output json --only-show-errors 2>$null
    if ($LASTEXITCODE -ne 0 -or -not "$output".Trim()) { return $null }
    ($output -join "`n") | ConvertFrom-Json
}

function Get-ToolVersion([string]$Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) { return $null }
    switch ($Name) {
        'az' { return (& az version --output json 2>$null | ConvertFrom-Json).'azure-cli' }
        'terraform' { return (& $TerraformCommand version -json 2>$null | ConvertFrom-Json).terraform_version }
        default { return 'found' }
    }
}

function New-Result([string]$Status, [string]$Check, [string]$Detail, [string]$Fix = '') {
    [pscustomobject]@{ Status = $Status; Check = $Check; Detail = $Detail; Fix = $Fix }
}

function Test-Tools([scriptblock]$VersionOf) {
    $azVersion = & $VersionOf 'az'
    if ($azVersion) { New-Result PASS 'Azure CLI' "az $azVersion" }
    else { New-Result FAIL 'Azure CLI' 'az is not installed or not on PATH.' 'Install it with ./scripts/install-tools.ps1, or see docs/tool-versions.md.' }
    $terraform = & $VersionOf 'terraform'
    if (-not $terraform) {
        New-Result FAIL 'Terraform' 'terraform is not installed or not on PATH.' 'Install Terraform 1.16 (docs/tool-versions.md#install-terraform-116).'
    } elseif ($terraform -notmatch '^1\.16\.(\d+)$' -or [int]$Matches[1] -lt 4) {
        New-Result FAIL 'Terraform' "Terraform $terraform found; the roots need ~> 1.16.4." 'Install Terraform 1.16.4 or a later 1.16 patch, not 1.17 (docs/tool-versions.md#install-terraform-116).'
    } else { New-Result PASS 'Terraform' "Terraform $terraform" }
    if (& $VersionOf 'git') { New-Result PASS 'Git' 'git found' }
    else { New-Result FAIL 'Git' 'git is not installed or not on PATH.' 'Install Git; the deployment runs from a clone of this repository.' }
    if (& $VersionOf 'docker') { New-Result PASS 'Docker' 'docker found' }
    else { New-Result WARN 'Docker' 'docker is not on this machine.' 'The image stage runs on the private host and needs a Docker engine that builds linux/amd64 there.' }
}

function Test-SubscriptionRoles([string[]]$Roles) {
    $names = @($Roles | Where-Object { $_ } | Sort-Object -Unique)
    $shown = if ($names) { $names -join ', ' } else { 'none' }
    $canAssign = $names -contains 'User Access Administrator' -or $names -contains 'Role Based Access Control Administrator'
    if ($names -contains 'Owner') {
        return New-Result PASS 'Azure roles' "Active roles on the subscription: $shown."
    }
    if ($names -contains 'Contributor' -and $canAssign) {
        return New-Result PASS 'Azure roles' "Active roles on the subscription: $shown."
    }
    $missing = if ($names -contains 'Contributor') { 'a role that can assign roles' } else { 'Contributor and a role that can assign roles' }
    New-Result FAIL 'Azure roles' "Active roles on the subscription: $shown. Missing $missing." ('Activate Owner, or Contributor plus User Access Administrator (or Role Based Access Control Administrator), ' +
        'on the subscription. Terraform creates resources and the role assignments the Lab and Foundry identities use. ' +
        'If the role is PIM-eligible, activate it first. Custom roles are not evaluated.')
}

function Test-AppRegistrationRights([string[]]$DirectoryRoles, $AllowedToCreateApps, [bool]$ServicePrincipal, [bool]$SkipSignIn) {
    $check = 'Entra app registration'
    if ($SkipSignIn) {
        return New-Result WARN $check 'Skipped: -NoSignIn. Without sign-in, everyone who can reach the Lab shares saved chats.' 'Prefer Entra sign-in (docs/lab-pages-and-access.md#turn-on-entra-sign-in).'
    }
    if ($ServicePrincipal) {
        return New-Result WARN $check 'Signed in as a service principal, so directory roles were not read.' 'Have a person with Application Developer or higher create the Lab app registration.'
    }
    $held = @($DirectoryRoles | Where-Object { $_ -in $appRegistrationRoles })
    if ($held) {
        return New-Result PASS $check "You can create the Lab's sign-in app registration ($($held -join ', '))." ('Setting Assignment required and granting admin consent still need an owner of the app ' +
            'or Cloud Application Administrator.')
    }
    if ($AllowedToCreateApps -eq $true) {
        return New-Result PASS $check 'Users in this tenant may register applications.' 'Granting admin consent still needs Cloud Application Administrator or Application Administrator.'
    }
    if ($AllowedToCreateApps -isnot [bool]) {
        return New-Result WARN $check ("Could not read the tenant's app registration policy, and you hold no directory role that can " +
            'register apps, so this was not decided.') ('Check by hand: in the Microsoft Entra admin center, open Users > User settings and look at ' +
            '"Users can register applications". If it is No, ask an Entra administrator for Application Developer, or to create the app ' +
            'registration for you (docs/lab-deployment.md#create-the-sign-in-app-registration).')
    }
    New-Result FAIL $check 'You cannot register applications in this tenant, and the Lab needs one for Microsoft Entra sign-in.' ('Ask an Entra administrator for Application Developer, or to create the app registration ' +
        'for you (docs/lab-deployment.md#create-the-sign-in-app-registration).')
}

function Get-Key([string]$Text) { ($Text -replace '\s', '').ToLowerInvariant() }

function Test-Providers([object[]]$Providers, [string]$Region, [string[]]$Required) {
    $byName = @{}
    foreach ($provider in $Providers) { $byName[$provider.namespace] = $provider }
    $missing = @($Required | Where-Object { $byName[$_].registrationState -ne 'Registered' })
    if ($missing) {
        New-Result FAIL 'Resource providers' "Not registered: $($missing -join ', ')." ("Register each with: az provider register --subscription <id> --namespace <name> --wait " +
            '(needs Contributor or Owner).')
    } else { New-Result PASS 'Resource providers' "All $($Required.Count) required providers are registered." }
    $unavailable = foreach ($namespace in $serviceTypes.Keys) {
        $type = @($byName[$namespace].resourceTypes | Where-Object { $_.resourceType -eq $serviceTypes[$namespace] })
        if (-not $type -or (Get-Key $Region) -notin @($type[0].locations | ForEach-Object { Get-Key $_ })) { "$namespace/$($serviceTypes[$namespace])" }
    }
    if ($unavailable) {
        New-Result FAIL 'Services in region' "Not offered in $Region for this subscription: $($unavailable -join ', ')." 'Choose another supported -Location, or ask Microsoft support to enable the service in this region.'
    } else { New-Result PASS 'Services in region' "Foundry, Container Apps, AI Search, Cosmos DB, Container Registry and Key Vault are offered in $Region." }
}

function Test-Region([string]$Region, [string[]]$Supported, [string[]]$SubscriptionRegions) {
    if ($Region -notin $Supported) {
        return New-Result FAIL 'Region' "$Region is not one of the regions this repository configures: $($Supported -join ', ')." ('Pick one of those regions. Other regions need a reviewed change to ' +
            'terraform/region-preferences.tf and the location validation in terraform/variables.tf.')
    }
    if ($Region -notin $SubscriptionRegions) {
        return New-Result FAIL 'Region' "$Region is not available to this subscription." 'Pick a region the subscription can use (az account list-locations).'
    }
    New-Result PASS 'Region' "$Region is supported and available."
}

function Test-RouterQuota([object[]]$Usage, $Requirement) {
    $check = 'Model Router quota'
    if ($null -eq $Usage) {
        return New-Result FAIL $check 'Could not read model quota for the region.' 'Check that Microsoft.CognitiveServices is registered and you can read the subscription.'
    }
    $entries = @($Usage | Where-Object { ($_.name.value -replace '-', '') -eq $Requirement.Name })
    if ($entries.Count -ne 1 -or $entries[0].limit -isnot [ValueType] -or $entries[0].currentValue -isnot [ValueType]) {
        return New-Result FAIL $check "No quota entry for $($Requirement.Name) in this region." ('Request Model Router quota in the Foundry portal, or choose another region. To pin one model instead, ' +
            'pass -DisableModelRouter to scripts/prepare-fresh-install.ps1.')
    }
    $free = $entries[0].limit - $entries[0].currentValue
    if ($free -lt $Requirement.Capacity) {
        return New-Result FAIL $check "$($Requirement.Name) has $free units free; the default deployment needs $($Requirement.Capacity)." 'Request more quota in the Foundry portal (Quota page), or choose another region.'
    }
    New-Result PASS $check "$($Requirement.Name) has $free units free; the default deployment needs $($Requirement.Capacity)."
}

function Get-SupportedRegions([string]$Root = $repositoryRoot) {
    $text = Get-Content -Raw -LiteralPath (Join-Path $Root 'terraform/variables.tf')
    $match = [regex]::Match($text, 'var\.location == null \|\| contains\(\[([^\]]+)\], var\.location\)')
    if (-not $match.Success) { throw 'Could not read the supported regions from terraform/variables.tf.' }
    @([regex]::Matches($match.Groups[1].Value, '"([a-z0-9]+)"') | ForEach-Object { $_.Groups[1].Value })
}

function Get-DeployDefaults([string]$Root = $repositoryRoot) {
    # Reuse deploy.ps1's provider list and its reading of the default Model Router from terraform/variables.tf.
    & {
        param($helper, $sub, $region)
        . $helper -Subscription $sub -Location $region
        $router = Get-DefaultModelRouterDeployment
        [pscustomobject]@{
            Providers = @($requiredProviders)
            Router    = Resolve-ModelRouterQuotaRequirement $router ([ordered]@{ model_deployment = $null; additional_model_deployments = @{} })
        }
    } (Join-Path $Root 'deploy.ps1') $Subscription $Location
}

function Get-IdentityResults($Account, [bool]$servicePrincipal) {
    # Only call this when the CLI's current tenant is the subscription's tenant.
    $results = [Collections.Generic.List[object]]::new()
    $principalId = if ($servicePrincipal) { (Get-AzJson @('ad', 'sp', 'show', '--id', $Account.user.name)).id } else { (Get-AzJson @('ad', 'signed-in-user', 'show')).id }
    $assignments = if ($principalId) {
        Get-AzJson @('role', 'assignment', 'list', '--assignee', $principalId, '--include-inherited', '--include-groups', '--scope', "/subscriptions/$Subscription")
    }
    if ($null -eq $assignments -and -not $principalId) {
        $results.Add((New-Result WARN 'Azure roles' 'Could not read your object ID, so role assignments were not checked.' 'Check them in the portal: Subscription > Access control (IAM) > Check access.'))
    } else {
        $results.Add((Test-SubscriptionRoles @($assignments | ForEach-Object { $_.roleDefinitionName })))
    }

    $directoryRoles = @()
    $allowedToCreateApps = $null
    if (-not $servicePrincipal -and -not $NoSignIn) {
        $memberOf = Get-AzJson @('rest', '--method', 'get', '--url', 'https://graph.microsoft.com/v1.0/me/memberOf/microsoft.graph.directoryRole?$select=displayName')
        $directoryRoles = @($memberOf.value | ForEach-Object { $_.displayName })
        $policy = Get-AzJson @('rest', '--method', 'get', '--url', 'https://graph.microsoft.com/v1.0/policies/authorizationPolicy')
        $allowedToCreateApps = $policy.defaultUserRolePermissions.allowedToCreateApps
    }
    $results.Add((Test-AppRegistrationRights $directoryRoles $allowedToCreateApps $servicePrincipal $NoSignIn.IsPresent))
    $results
}

function Invoke-SubscriptionCheck {
    if (-not $Subscription) { throw 'Pass -Subscription with the ID of the subscription you will deploy to.' }
    $results = [Collections.Generic.List[object]]::new()
    foreach ($result in Test-Tools ${function:Get-ToolVersion}) { $results.Add($result) }
    if (@($results | Where-Object { $_.Check -eq 'Azure CLI' -and $_.Status -eq 'FAIL' })) { return $results }

    $account = Get-AzJson @('account', 'show', '--subscription', $Subscription)
    if ($null -eq $account -or $account.id -ne $Subscription) {
        $results.Add((New-Result FAIL 'Sign-in' "Not signed in to subscription $Subscription." "Run az login, then az account set --subscription $Subscription."))
        return $results
    }
    $servicePrincipal = $account.user.type -eq 'servicePrincipal'
    $results.Add((New-Result PASS 'Sign-in' "Signed in as $($account.user.name) to '$($account.name)' (tenant $($account.tenantId))."))

    # Microsoft Graph calls and the object ID lookup use the CLI's default context, which can be another tenant.
    $current = Get-AzJson @('account', 'show')
    if ($null -eq $current -or $current.tenantId -ne $account.tenantId) {
        $results.Add((New-Result FAIL 'Tenant' ("The Azure CLI's current tenant ($(if ($current) { $current.tenantId } else { 'unknown' })) is not the tenant of " +
            "subscription $Subscription ($($account.tenantId)), so your roles and app registration rights were not checked.") (
            "Run az account set --subscription $Subscription, or az login --tenant $($account.tenantId) if that fails, then run this check again.")))
    } else {
        foreach ($result in Get-IdentityResults $account $servicePrincipal) { $results.Add($result) }
    }

    $defaults = Get-DeployDefaults
    $regions = @(Get-AzJson @('account', 'list-locations', '--subscription', $Subscription) | ForEach-Object { $_.name })
    $results.Add((Test-Region $Location (Get-SupportedRegions) $regions))
    $providers = @(Get-AzJson @('provider', 'list', '--subscription', $Subscription, '--expand', 'resourceTypes/locations'))
    foreach ($result in Test-Providers $providers $Location (@($defaults.Providers) + $budgetProvider)) { $results.Add($result) }
    $usage = Get-AzJson @('cognitiveservices', 'usage', 'list', '--location', $Location, '--subscription', $Subscription)
    $results.Add((Test-RouterQuota @($usage) $defaults.Router))
    $results
}

function Write-Report([object[]]$Results) {
    $Results | Format-Table Status, Check, Detail -Wrap -AutoSize | Out-Host
    $todo = @($Results | Where-Object { $_.Status -ne 'PASS' -and $_.Fix })
    if ($todo) {
        Write-Host 'How to fix:'
        foreach ($result in $todo) { Write-Host "  [$($result.Status)] $($result.Check): $($result.Fix)" }
    }
    Write-Host ('Read-only check: nothing was registered, assigned or deployed. It does not check Azure Policy, ' +
        'Container Apps, AI Search or Cosmos DB capacity, or private networking. After you prepare the inputs, ' +
        'run ./deploy.ps1 -Subscription <id> -Stage preflight.')
}

if ($MyInvocation.InvocationName -eq '.') { return }
$results = @(Invoke-SubscriptionCheck)
if ($Json) { $results | ConvertTo-Json -Depth 4 } else { Write-Report $results }
if (@($results | Where-Object Status -eq 'FAIL').Count) { exit 1 }
