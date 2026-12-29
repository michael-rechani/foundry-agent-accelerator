#Requires -Version 7.0
# Offline checks for scripts/check-subscription.ps1. Every az call is a double; nothing reaches Azure.
$ErrorActionPreference = 'Stop'
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$subscription = '11111111-2222-3333-4444-555555555555'
. (Join-Path $root 'scripts/check-subscription.ps1') -Subscription $subscription -Location westus3

function Assert-Equal($Expected, $Actual, [string]$Name) {
    if ($Expected -ne $Actual) { throw "$Name failed: expected '$Expected', got '$Actual'." }
}
function Assert-Match([string]$Pattern, [string]$Actual, [string]$Name) {
    if ($Actual -notmatch $Pattern) { throw "$Name failed: '$Actual' does not match '$Pattern'." }
}

# Roles: Owner, or Contributor plus a role that can assign roles.
Assert-Equal PASS (Test-SubscriptionRoles @('Owner')).Status 'Owner is enough'
Assert-Equal PASS (Test-SubscriptionRoles @('Contributor', 'User Access Administrator')).Status 'Contributor + UAA is enough'
Assert-Equal PASS (Test-SubscriptionRoles @('Contributor', 'Role Based Access Control Administrator')).Status 'Contributor + RBAC Admin is enough'
$contributorOnly = Test-SubscriptionRoles @('Contributor', 'Reader')
Assert-Equal FAIL $contributorOnly.Status 'Contributor alone cannot create role assignments'
Assert-Match 'a role that can assign roles' $contributorOnly.Detail 'the missing role is named'
Assert-Match 'PIM-eligible' $contributorOnly.Fix 'the fix mentions activating eligible roles'
Assert-Equal FAIL (Test-SubscriptionRoles @()).Status 'no roles fails'

# App registration for Entra sign-in.
Assert-Equal PASS (Test-AppRegistrationRights @('Application Developer') $false $false $false).Status 'Application Developer can register the app'
Assert-Equal PASS (Test-AppRegistrationRights @() $true $false $false).Status 'tenant lets users register apps'
$blocked = Test-AppRegistrationRights @('Reports Reader') $false $false $false
Assert-Equal FAIL $blocked.Status 'no right to register apps fails'
Assert-Match 'create-the-sign-in-app-registration' $blocked.Fix 'the fix links the app registration steps'
Assert-Equal WARN (Test-AppRegistrationRights @() $null $true $false).Status 'a service principal cannot read directory roles'
Assert-Equal WARN (Test-AppRegistrationRights @() $false $false $true).Status '-NoSignIn is a warning, not a pass'
$unknown = Test-AppRegistrationRights @() $null $false $false
Assert-Equal WARN $unknown.Status 'an unreadable app registration policy is unknown, not a denial'
Assert-Match 'Users can register applications' $unknown.Fix 'the fix says how to check by hand'

# Region: only the configured regions, and only ones the subscription can use.
$supported = Get-SupportedRegions $root
if ('westus3' -notin $supported) { throw 'The supported regions are read from terraform/variables.tf.' }
Assert-Equal PASS (Test-Region westus3 $supported @('westus3', 'eastus')).Status 'supported and available'
Assert-Match 'region-preferences' (Test-Region westeurope $supported @('westeurope')).Fix 'an unconfigured region names the files to change'
Assert-Equal FAIL (Test-Region westus3 $supported @('eastus')).Status 'a region the subscription cannot use fails'

# Providers and the services the default install creates in the region.
function New-Provider([string]$Namespace, [string]$State = 'Registered', [string[]]$Locations = @('West US 3')) {
    $types = @()
    if ($serviceTypes.Contains($Namespace)) { $types = @([pscustomobject]@{ resourceType = $serviceTypes[$Namespace]; locations = $Locations }) }
    [pscustomobject]@{ namespace = $Namespace; registrationState = $State; resourceTypes = $types }
}
$required = @('Microsoft.App', 'Microsoft.CognitiveServices', 'Microsoft.Search', 'Microsoft.DocumentDB', 'Microsoft.ContainerRegistry', 'Microsoft.KeyVault', 'Microsoft.Consumption')
$providers = @($required | ForEach-Object { New-Provider $_ })
$ok = @(Test-Providers $providers westus3 $required)
Assert-Equal 'PASS PASS' (($ok | ForEach-Object Status) -join ' ') 'registered providers offered in the region pass'
$providers[6] = New-Provider 'Microsoft.Consumption' 'NotRegistered'
$providers[1] = New-Provider 'Microsoft.CognitiveServices' 'Registered' @('East US')
$bad = @(Test-Providers $providers westus3 $required)
Assert-Equal FAIL $bad[0].Status 'an unregistered provider fails'
Assert-Match 'Microsoft.Consumption' $bad[0].Detail 'the unregistered provider is named'
Assert-Match 'az provider register' $bad[0].Fix 'the fix gives the command'
Assert-Match 'Microsoft.CognitiveServices/accounts' $bad[1].Detail 'a service missing from the region is named'

# Model Router quota.
$requirement = [pscustomobject]@{ Name = 'OpenAI.GlobalStandard.ModelRouter'; Capacity = 250 }
$quota = [pscustomobject]@{ name = @{ value = 'OpenAI.GlobalStandard.model-router' }; limit = 1000; currentValue = 700 }
Assert-Equal PASS (Test-RouterQuota @($quota) $requirement).Status 'enough free quota passes'
$quota.currentValue = 900
Assert-Match '100 units free' (Test-RouterQuota @($quota) $requirement).Detail 'too little quota names what is free'
Assert-Match 'DisableModelRouter' (Test-RouterQuota @() $requirement).Fix 'no quota entry suggests pinning one model'
Assert-Equal FAIL (Test-RouterQuota $null $requirement).Status 'unreadable quota fails'

# Tools.
$versions = @{ az = '2.75.0'; terraform = '1.17.2'; git = 'found'; docker = $null }
$tools = @(Test-Tools { param($name) $versions[$name] })
Assert-Equal 'PASS FAIL PASS WARN' (($tools | ForEach-Object Status) -join ' ') 'Terraform 1.17 fails and missing Docker warns'
$versions.terraform = '1.16.7'
Assert-Equal PASS (@(Test-Tools { param($name) $versions[$name] })[1]).Status 'Terraform 1.16.7 passes'

# The whole check, end to end, with doubles for every az call.
$defaults = Get-DeployDefaults $root
if ($defaults.Router.Name -ne 'OpenAI.GlobalStandard.ModelRouter' -or $defaults.Router.Capacity -le 0) { throw 'The default Model Router requirement comes from terraform/variables.tf.' }
if ('Microsoft.App' -notin $defaults.Providers) { throw 'The provider list comes from deploy.ps1.' }
function Get-ToolVersion([string]$Name) { @{ az = '2.75.0'; terraform = '1.16.7'; git = 'found'; docker = 'found' }[$Name] }
$script:calls = [Collections.Generic.List[string]]::new()
function Get-AzJson([string[]]$Arguments) {
    $script:calls.Add(($Arguments -join ' '))
    switch -Regex ($Arguments -join ' ') {
        '^account show --subscription' { return [pscustomobject]@{ id = $subscription; name = 'Test'; tenantId = 'tenant'; user = @{ name = 'me@example.com'; type = 'user' } } }
        '^account show$' { return [pscustomobject]@{ id = 'other-subscription'; tenantId = $script:cliTenant } }
        '^ad signed-in-user show' { return [pscustomobject]@{ id = 'object-id' } }
        '^role assignment list' { return @([pscustomobject]@{ roleDefinitionName = 'Contributor' }) }
        'memberOf' { return [pscustomobject]@{ value = @() } }
        'authorizationPolicy' { return $script:policy }
        '^account list-locations' { return @([pscustomobject]@{ name = 'westus3' }) }
        '^provider list' { return @(@($defaults.Providers) + 'Microsoft.Consumption' | ForEach-Object { New-Provider $_ }) }
        '^cognitiveservices usage list' { return @([pscustomobject]@{ name = @{ value = 'OpenAI.GlobalStandard.ModelRouter' }; limit = 1000; currentValue = 0 }) }
        default { throw "Unexpected az call: $_" }
    }
}
function Get-Statuses {
    $byCheck = @{}
    foreach ($result in @(Invoke-SubscriptionCheck)) { $byCheck[$result.Check] = $result }
    $byCheck
}
$script:cliTenant = 'tenant'
$script:policy = [pscustomobject]@{ defaultUserRolePermissions = @{ allowedToCreateApps = $true } }
$byCheck = @{}
foreach ($entry in (Get-Statuses).GetEnumerator()) { $byCheck[$entry.Key] = $entry.Value.Status }
Assert-Equal FAIL $byCheck['Azure roles'] 'end to end: Contributor alone fails'
Assert-Equal PASS $byCheck['Entra app registration'] 'end to end: the tenant policy allows app registration'
Assert-Equal $false $byCheck.ContainsKey('Tenant') 'end to end: no tenant problem when the CLI is in the subscription tenant'

# The CLI's current tenant differs from the subscription's: no directory lookup runs against the wrong tenant.
$script:cliTenant = 'some-other-tenant'
$script:calls.Clear()
$mismatch = Get-Statuses
Assert-Equal FAIL $mismatch['Tenant'].Status 'a tenant mismatch fails'
Assert-Match 'az account set --subscription 11111111-2222-3333-4444-555555555555' $mismatch['Tenant'].Fix 'the fix selects the subscription'
Assert-Match 'az login --tenant tenant' $mismatch['Tenant'].Fix 'the fix names the right tenant'
Assert-Equal $false ($mismatch.ContainsKey('Azure roles') -or $mismatch.ContainsKey('Entra app registration')) 'identity checks are skipped on a mismatch'
if (@($script:calls | Where-Object { $_ -match '^(ad |rest |role )' })) { throw "A directory call ran against the wrong tenant: $($script:calls -join '; ')" }
Assert-Equal PASS $mismatch['Model Router quota'].Status 'subscription-scoped checks still run on a mismatch'

# An unreadable tenant policy is a warning end to end.
$script:cliTenant = 'tenant'
$script:policy = $null
Assert-Equal WARN (Get-Statuses)['Entra app registration'].Status 'end to end: an unreadable policy warns'
Assert-Equal PASS $byCheck['Model Router quota'] 'end to end: quota passes'
Assert-Equal PASS $byCheck['Services in region'] 'end to end: services pass'
foreach ($call in $script:calls) {
    if ($call -match '\b(create|update|delete|register|set|assign)\b' -and $call -notmatch '^rest --method get') { throw "A check made a write call: $call" }
}

Write-Host 'check-subscription tests passed.'
