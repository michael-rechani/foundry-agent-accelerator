#Requires -Version 7.0
<#
.SYNOPSIS
One entry point that deploys the Lab and its platform from a subscription and this repo.

.DESCRIPTION
Runs the stages you select, always in this order: preflight, bootstrap (state backend), platform,
runner, lab-foundation (registry and network only), image (private build), lab, identity, verify,
agents. With no -Stage, it runs preflight, platform, lab-foundation, image, lab and verify.
Four stages are opt-in and never run by default: bootstrap (the private state backend; run it
once, first, in the working copy that keeps its state), runner (the private CI VM; needs
-ApproveSharedEgress and an SSH public key), identity (Entra apps, roles and GitHub
environments; needs rights to create them and a GitHub token), and agents (billable). Every
Terraform stage shows its plan and applies only after you type "apply". Nothing is applied
without an approved plan. Public exposure needs separate, specific approval; reviewing a
deployment plan does not authorize public resources.

A plan that deletes or replaces any resource is refused, with -PlanOnly too, and the addresses
are listed. Typing "apply" doesn't override that. After reviewing the plan, run that one stage
again with -ApproveDelete and the exact address of every resource you accept losing.

Terraform defaults supply the Lab's title and visible agents. Ignored input files hold your
subscription, platform naming, and the Lab's platform-state connection.

The state account is private, so after bootstrap run the remaining stages from an approved
private host (see terraform/bootstrap/README.md). State account/container selection and
backend initialization approval are explicit. This helper never migrates state.

Missing ignored inputs (backend.hcl, terraform.tfvars, dev.tfvars) are created with defaults.
Existing ones are never overwritten.

Preflight needs terraform/terraform.tfvars.json, which only scripts/prepare-fresh-install.ps1
writes. On a new install, run -Stage bootstrap first (no preflight) in the working copy that keeps
its state, run scripts/prepare-fresh-install.ps1 in a clean checkout, then run the default stages
there, starting with preflight. Once the prepared JSON inputs exist, this script refuses
-Stage bootstrap. See docs/zero-to-first-reply.md for the full path.

.EXAMPLE
./deploy.ps1 -Subscription 00000000-0000-0000-0000-000000000000 -StateAccount <name> -StateContainer <name> -Stage bootstrap

.EXAMPLE
./deploy.ps1 -Subscription 00000000-0000-0000-0000-000000000000 -Stage preflight

.EXAMPLE
./deploy.ps1 -Subscription 00000000-0000-0000-0000-000000000000 -StateAccount <name> -StateContainer <name> -ApproveBackendInitialization -Stage lab-foundation, image, lab, verify

.EXAMPLE
./deploy.ps1 -Subscription 00000000-0000-0000-0000-000000000000 -StateAccount <name> -StateContainer <name> -ApproveBackendInitialization -Stage platform -ApproveDelete 'azurerm_private_endpoint.cosmosdb'
#>
[CmdletBinding()]
param(
    [ValidatePattern('^[0-9a-fA-F-]{36}$')][string]$Subscription,
    [ValidateSet('preflight', 'bootstrap', 'platform', 'runner', 'lab-foundation', 'image', 'lab', 'identity', 'verify', 'agents')]
    [string[]]$Stage = @('preflight', 'platform', 'lab-foundation', 'image', 'lab', 'verify'),
    [ValidatePattern('^[a-z0-9]{2,10}$')][string]$Environment = 'dev',
    [ValidatePattern('^[a-z0-9][a-z0-9-]{1,5}[a-z0-9]$')][string]$BaseName = 'aifnd',
    [string]$Location = 'westus3',
    [ValidatePattern('^[A-Za-z0-9_.()-]+$')][string]$StateResourceGroup = 'rg-tfstate',
    [ValidatePattern('^[a-z0-9]{3,24}$')][string]$StateAccount,
    [ValidatePattern('^[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])$')][string]$StateContainer,
    [switch]$ApproveBackendInitialization,
    [string]$BlobPrivateDnsZoneId,
    [string]$Tag,
    [string[]]$Agent,
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$')][string]$AgentModel,
    # Removed. Kept hidden only so an old command line gets a clear error instead of a generic one.
    [Parameter(DontShow)][string]$ModelQuotaName,
    [Parameter(DontShow)][int]$ModelCapacity,
    [string]$GitHubRepository,
    [string[]]$RecordingReviewerId,
    [string]$RunnerSshPublicKeyPath,
    [ValidatePattern('^[A-Za-z0-9_.-]+$')][string]$RunnerNatGatewayName,
    [string[]]$RegistryPrivateEndpointIps,
    [string[]]$FoundryPrivateEndpointIps,
    [string[]]$StateBackendPrivateEndpointIps,
    [switch]$ApproveSharedEgress,
    [switch]$PlanOnly,
    # Exact Terraform addresses the selected stage may delete or replace. Any other delete is still refused.
    [string[]]$ApproveDelete,
    [switch]$LocalState,
    [switch]$IncludeAgentCall,
    [string]$TerraformCommand = 'terraform'
)
$ErrorActionPreference = 'Stop'
$script:PlanOnlyStopped = $false
$stageOrder = @('preflight', 'bootstrap', 'platform', 'runner', 'lab-foundation', 'image', 'lab', 'identity', 'verify', 'agents')
$bootstrapDir = Join-Path $PSScriptRoot 'terraform/bootstrap'
$platformDir = Join-Path $PSScriptRoot 'terraform'
$runnerDir = Join-Path $PSScriptRoot 'terraform/runner'
$identityDir = Join-Path $PSScriptRoot 'terraform/identity'
$labDir = Join-Path $PSScriptRoot 'workbench/infra'
$requiredProviders = @(
    'Microsoft.App', 'Microsoft.Authorization', 'Microsoft.CognitiveServices', 'Microsoft.Compute',
    'Microsoft.ContainerRegistry', 'Microsoft.DocumentDB', 'Microsoft.Insights', 'Microsoft.KeyVault',
    'Microsoft.ManagedIdentity', 'Microsoft.Network', 'Microsoft.OperationalInsights', 'Microsoft.Search',
    'Microsoft.Storage'
)

function Get-StageOrder([string[]]$Requested) {
    @($stageOrder | Where-Object { $Requested -contains $_ })
}

function Assert-StageSelection([string[]]$Requested) {
    if ($Requested -contains 'bootstrap' -and
        (Test-Path -LiteralPath (Join-Path $platformDir 'terraform.tfvars.json')) -and
        (Test-Path -LiteralPath (Join-Path $labDir 'dev.tfvars.json'))) {
        throw 'Prepared JSON platform/Lab inputs forbid the bootstrap stage. Select later stages explicitly and retain bootstrap ownership in its original working copy.'
    }
}

function Test-PrivateAddress([string]$Address) {
    $ip = [Net.IPAddress]::Parse($Address)
    if ($ip.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) { return $false }
    $b = $ip.GetAddressBytes()
    ($b[0] -eq 10) -or ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) -or ($b[0] -eq 192 -and $b[1] -eq 168)
}

function Test-PrivateHost([string]$HostName) {
    try { $addresses = [Net.Dns]::GetHostAddresses($HostName) } catch { return $false }
    if ($addresses.Count -eq 0) { return $false }
    -not @($addresses | Where-Object { -not (Test-PrivateAddress $_.ToString()) })
}

function Get-RegistryName([string]$SubscriptionId, [string]$Base, [string]$EnvironmentName = 'dev') {
    # Registry names are global. Other environments add their name to the hash so they can't collide with dev;
    # dev keeps the original hash so an adopted dev registry keeps its name.
    $seed = $SubscriptionId.ToLowerInvariant()
    if ($EnvironmentName -ne 'dev') { $seed += "/$($EnvironmentName.ToLowerInvariant())" }
    $bytes = [Text.Encoding]::UTF8.GetBytes($seed)
    $hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes)).ToLowerInvariant().Substring(0, 8)
    'acr' + ($Base -replace '[^a-z0-9]', '') + $hash
}

function Get-TfvarsValue([string]$Path, [string]$Name) {
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $match = [regex]::Match((Get-Content -LiteralPath $Path -Raw), "(?m)^\s*$([regex]::Escape($Name))\s*=\s*""([^""]*)""")
    if ($match.Success) { $match.Groups[1].Value } else { $null }
}

function New-BackendHcl([string]$Account, [string]$Key) {
    @"
resource_group_name  = "$StateResourceGroup"
storage_account_name = "$Account"
container_name       = "$StateContainer"
key                  = "$Key"
subscription_id      = "$Subscription"
use_azuread_auth     = true
use_cli              = true
"@
}

function Get-ImageDigest([string[]]$BuildOutput) {
    $found = @($BuildOutput | ForEach-Object { [regex]::Match("$_", '@(sha256:[a-f0-9]{64})\s*$') } | Where-Object Success)
    if ($found.Count -eq 0) { throw 'The image build did not report a digest.' }
    $found[-1].Groups[1].Value
}

function Get-AgentModelFromOutputs([string]$Json) {
    try { $outputs = ConvertFrom-Json -InputObject $Json -AsHashtable -ErrorAction Stop } catch [System.ArgumentException] {
        throw 'Platform Terraform outputs must be valid JSON.'
    }
    if ($outputs -isnot [System.Collections.IDictionary]) { throw 'Platform Terraform outputs must be a JSON object.' }
    foreach ($name in 'model_router_deployment_name', 'model_deployment_name') {
        if (-not $outputs.Contains($name)) { continue }
        $entry = $outputs[$name]
        if ($entry -isnot [System.Collections.IDictionary] -or -not $entry.Contains('value')) {
            throw "Platform Terraform output $name must contain a value."
        }
        $value = $entry['value']
        if ($name -eq 'model_router_deployment_name' -and $null -eq $value) { continue }
        if ($value -isnot [string] -or $value -cnotmatch '^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$') {
            throw "Platform Terraform output $name must be a valid model deployment name."
        }
        return [pscustomobject]@{ Name = $value; Source = if ($name -eq 'model_router_deployment_name') { 'router' } else { 'fixed' } }
    }
    throw 'Platform Terraform state has no primary model deployment output.'
}

function Write-NewFile([string]$Path, [string]$Content) {
    if (Test-Path -LiteralPath $Path) { return }
    Set-Content -LiteralPath $Path -Value $Content
    Write-Host "Created $(Resolve-Path -Relative $Path). It is ignored by git; review it."
}

function Invoke-Native([string]$Command, [string[]]$Arguments) {
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command $($Arguments -join ' ') failed with exit code $LASTEXITCODE." }
}

function Get-Native([string]$Command, [string[]]$Arguments) {
    $output = & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Command $($Arguments -join ' ') failed with exit code $LASTEXITCODE." }
    "$output".Trim()
}

function Confirm-Apply([string]$Label) {
    if ([Console]::IsInputRedirected) { throw "Applying $Label needs an interactive approval. Run it from a terminal." }
    (Read-Host "Review the plan above. Type 'apply' to apply $Label") -ceq 'apply'
}

$unreadablePlan = "Could not read the saved plan as JSON, so deletes can't be ruled out. Nothing was applied."

function Read-SavedPlan([string]$Directory, [string]$Plan) {
    # The JSON holds sensitive values in clear text: keep it in memory and never put it, or a parser error that quotes it, in a message.
    try { Get-Native $TerraformCommand @("-chdir=$Directory", 'show', '-json', $Plan) | ConvertFrom-Json -AsHashtable -NoEnumerate }
    catch { throw $unreadablePlan }
}

function Get-PlannedDeletes([string]$Directory, [string]$Plan) {
    $planJson = Read-SavedPlan $Directory $Plan
    if ($planJson -isnot [System.Collections.IDictionary] -or $planJson.format_version -notmatch '^1\.' -or
        $planJson.planned_values -isnot [System.Collections.IDictionary]) { throw $unreadablePlan }
    if (-not $planJson.Contains('resource_changes')) {
        # Terraform leaves the list out when only outputs change.
        if ($planJson.output_changes -is [System.Collections.IDictionary] -and $planJson.output_changes.Count) { return }
        throw $unreadablePlan
    }
    if ($planJson.resource_changes -isnot [array]) { throw $unreadablePlan }
    foreach ($resource in $planJson.resource_changes) {
        if ($resource -isnot [System.Collections.IDictionary] -or $resource.address -isnot [string] -or -not $resource.address -or
            $resource.change -isnot [System.Collections.IDictionary]) { throw $unreadablePlan }
        $actions = $resource.change.actions
        if ($actions -isnot [array] -or -not $actions.Count -or @($actions | Where-Object { $_ -isnot [string] -or $_ -cnotin @('no-op', 'create', 'read', 'update', 'delete', 'forget') }).Count) { throw $unreadablePlan }
        if ($actions -ccontains 'delete') {
            [pscustomobject]@{ Address = $resource.address; Kind = if ($actions -ccontains 'create') { 'replace' } else { 'delete' } }
        }
    }
}

function Assert-PlanDeletesApproved([string]$Directory, [string]$Label, [string]$Plan) {
    $deletes = @(Get-PlannedDeletes $Directory $Plan)
    if (-not $deletes.Count) { return }
    # Ordinal: -ccontains treats some different Unicode strings as equal, so one approval could cover two addresses.
    $approved = [System.Collections.Generic.HashSet[string]]::new([string[]]@($ApproveDelete), [StringComparer]::Ordinal)
    Write-Host "`nThe $Label plan deletes or replaces $($deletes.Count) resource(s):"
    foreach ($item in $deletes) {
        $mark = if ($approved.Contains($item.Address)) { ' (approved with -ApproveDelete)' } else { '' }
        Write-Host "  $($item.Kind): $($item.Address)$mark"
    }
    $blocked = @($deletes | Where-Object { -not $approved.Contains($_.Address) })
    if (-not $blocked.Count) { return }
    $addresses = [System.Collections.Generic.HashSet[string]]::new([string[]]@($deletes | ForEach-Object { $_.Address }), [StringComparer]::Ordinal)
    $list = @($addresses | ForEach-Object { "'$($_.Replace("'", "''"))'" }) -join ', '
    throw ("Refused: the $Label plan deletes or replaces resources that weren't approved. A replacement also deletes the original resource and any data in it. " +
        "Find out why before going further. If you accept losing every resource listed, run this one stage again with: -ApproveDelete $list")
}

function Invoke-ReviewedApply([string]$Directory, [string]$Label, [string[]]$PlanArguments = @(), [scriptblock]$PlanCheck = $null) {
    $plan = Join-Path ([IO.Path]::GetTempPath()) ("deploy-$Label-" + [guid]::NewGuid().ToString('N') + '.tfplan')
    try {
        & $TerraformCommand "-chdir=$Directory" plan -input=false -detailed-exitcode "-out=$plan" @PlanArguments
        switch ($LASTEXITCODE) {
            0 { Write-Host "$Label has no changes."; return }
            2 { }
            default { throw "The $Label plan failed." }
        }
        if ($PlanCheck) { & $PlanCheck $Directory $plan }
        Assert-PlanDeletesApproved $Directory $Label $plan
        if ($PlanOnly) {
            Write-Host "PlanOnly: stopped before applying $Label. Later stages need it applied first."
            $script:PlanOnlyStopped = $true
            return
        }
        if (-not (Confirm-Apply $Label)) { throw "Applying $Label was not approved." }
        Invoke-Native $TerraformCommand @("-chdir=$Directory", 'apply', '-input=false', $plan)
    } finally {
        Remove-Item -LiteralPath $plan -Force -ErrorAction SilentlyContinue
    }
}

function Get-StateAccount {
    Assert-BackendSelection
    # ARM only: no container listing, blob reads, keys, or state inspection.
    $account = Get-Native 'az' @('storage', 'account', 'show', '--subscription', $Subscription, '--resource-group', $StateResourceGroup, '--name', $StateAccount, '--output', 'json', '--only-show-errors') | ConvertFrom-Json
    if ($account.name -ne $StateAccount -or $account.publicNetworkAccess -ne 'Disabled' -or $account.allowSharedKeyAccess -ne $false) {
        throw 'The selected backend must exist, disable public network access, and disable shared-key access.'
    }
    $containerId = "/subscriptions/$Subscription/resourceGroups/$StateResourceGroup/providers/Microsoft.Storage/storageAccounts/$StateAccount/blobServices/default/containers/$StateContainer"
    $container = Get-Native 'az' @('rest', '--method', 'GET', '--url',
        "https://management.azure.com/${containerId}?api-version=2025-01-01", '--output', 'json', '--only-show-errors') | ConvertFrom-Json
    if ($container.id -ne $containerId -or $container.properties.publicAccess -ne 'None') {
        throw 'The explicitly selected backend container must exist and disallow anonymous access. No state blobs were inspected.'
    }
    $StateAccount
}

function Assert-BackendSelection {
    if (-not $StateAccount -or -not $StateContainer -or $StateContainer -match '--') {
        throw 'Select -StateAccount and -StateContainer explicitly. Account discovery and implicit container selection are not allowed.'
    }
}

function Assert-BackendConfig([string]$Path, [string]$Key) {
    if (-not (Test-Path -LiteralPath $Path)) { return }
    $expected = New-BackendHcl $StateAccount $Key
    # Only the helper's exact schema is accepted; extra credentials or alternate
    # endpoints must not override the reviewed Entra/private backend selection.
    $normalize = { param($text) (($text -split '\r?\n' | ForEach-Object { $_.Trim() } | Where-Object { $_ }) -join "`n") }
    if ((& $normalize (Get-Content -LiteralPath $Path -Raw)) -cne (& $normalize $expected)) {
        throw 'Existing backend.hcl differs from the explicit backend selection. Restore reviewed ownership inputs; the helper will not rewrite or migrate it.'
    }
}

function Initialize-Backend([string]$Directory, [string]$Key) {
    Assert-BackendSelection
    if (-not $ApproveBackendInitialization) {
        throw 'Backend initialization can access state. Confirm ownership, the root-specific key, and the runner-only writer policy, then explicitly pass -ApproveBackendInitialization.'
    }
    Assert-BackendConfig (Join-Path $Directory 'backend.hcl') $Key
    if (Get-ChildItem -LiteralPath $Directory -Filter 'terraform.tfstate*' -File) {
        throw 'Local state or a local backup exists. Automatic migration is forbidden; preserve it and use a separately reviewed state-ownership procedure.'
    }
    $account = Get-StateAccount
    if (-not (Test-PrivateHost "$account.blob.core.windows.net")) {
        throw "This host can't reach the state account $account privately. Run from a host on a network peered to the state VNet (terraform/bootstrap/README.md)."
    }
    Write-NewFile (Join-Path $Directory 'backend.hcl') (New-BackendHcl $account $Key)
    $arguments = @("-chdir=$Directory", 'init', '-backend-config=backend.hcl', '-input=false')
    Invoke-Native $TerraformCommand $arguments
}

function Assert-PlatformPlanKeepsExistingGroup([string]$Directory, [string]$Plan) {
    # A missing backend.tf or wrong key silently gives empty state, so the plan would recreate everything.
    $planJson = Read-SavedPlan $Directory $Plan
    $group = @($planJson.resource_changes | Where-Object { $_.address -eq 'azurerm_resource_group.this' -and $_.change.actions -contains 'create' }) | Select-Object -First 1
    if (-not $group) { return }
    $name = $group.change.after.name
    if ((Get-Native 'az' @('group', 'exists', '--name', $name, '--subscription', $Subscription, '--only-show-errors')) -eq 'true') {
        throw "The platform plan would create resource group $name, but it already exists. Terraform is using empty or wrong state: check terraform/backend.tf, backend.hcl and the state key before planning again."
    }
}

function Initialize-PlatformRoot {
    if ($LocalState) {
        if (Test-Path -LiteralPath (Join-Path $platformDir 'backend.tf')) { throw '-LocalState conflicts with terraform/backend.tf. Remove one.' }
        Invoke-Native $TerraformCommand @("-chdir=$platformDir", 'init', '-input=false')
        return
    }
    Write-NewFile (Join-Path $platformDir 'backend.tf') "terraform {`n  backend `"azurerm`" {}`n}`n"
    Initialize-Backend $platformDir "ai-foundry/$Environment.tfstate"
}

function New-StateObject([string]$Account, [string]$Key) {
    @"
{
  subscription_id      = "$Subscription"
  resource_group_name  = "$StateResourceGroup"
  storage_account_name = "$Account"
  container_name       = "$StateContainer"
  key                  = "$Key"
}
"@
}

function Get-PythonCommand {
    foreach ($candidate in @('python', 'python3')) {
        if (Get-Command $candidate -ErrorAction SilentlyContinue) { return $candidate }
    }
    $null
}

function Get-FlagshipAgentCatalog {
    $catalogPath = Join-Path $PSScriptRoot 'workbench/agents.json'
    if (-not (Test-Path -LiteralPath $catalogPath -PathType Leaf)) { return @() }
    $entries = Get-Content -LiteralPath $catalogPath -Raw | ConvertFrom-Json
    @($entries)
}

function Get-RunnerSshPublicKey {
    $candidates = if ($RunnerSshPublicKeyPath) {
        @($RunnerSshPublicKeyPath)
    } elseif (-not [string]::IsNullOrWhiteSpace($HOME)) {
        @('id_ed25519.pub', 'id_rsa.pub') | ForEach-Object { Join-Path (Join-Path $HOME '.ssh') $_ }
    } else {
        @()
    }
    $path = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $path) { throw 'The runner needs an SSH public key. Pass -RunnerSshPublicKeyPath. Only the public key is used; the VM has no inbound path.' }
    $raw = Get-Content -LiteralPath $path -Raw
    if ([string]::IsNullOrWhiteSpace($raw)) { throw "$path is not an SSH public key." }
    $key = $raw.Trim()
    if ($key -notmatch '^ssh-(ed25519|rsa) ' -or $key -match 'PRIVATE KEY') { throw "$path is not an SSH public key." }
    $key
}

function Get-GitHubRepositoryName {
    if ($GitHubRepository) { return $GitHubRepository }
    $url = Get-Native 'git' @('-C', $PSScriptRoot, 'remote', 'get-url', 'origin')
    $match = [regex]::Match($url, 'github\.com[:/]([^/]+/[^/]+?)(\.git)?$')
    if (-not $match.Success) { throw 'Could not read the GitHub repository from the origin remote. Pass -GitHubRepository owner/name.' }
    $match.Groups[1].Value
}

function Initialize-GitHubToken {
    if ($env:GITHUB_TOKEN) { return }
    if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { throw 'The identity stage needs GITHUB_TOKEN or the gh CLI signed in with repo admin rights.' }
    $env:GITHUB_TOKEN = Get-Native 'gh' @('auth', 'token')
}

function Get-LabInputFile {
    if (Test-Path -LiteralPath (Join-Path $labDir 'dev.tfvars.json')) { return 'dev.tfvars.json' }
    'dev.tfvars'
}

function Get-ExplicitPlatformInputs {
    $path = Join-Path $platformDir 'terraform.tfvars.json'
    $overrides = @(Get-ChildItem -LiteralPath $platformDir -File -Force | Where-Object {
            $_.Name -eq 'terraform.tfvars' -or $_.Name -like '*.auto.tfvars' -or $_.Name -like '*.auto.tfvars.json'
        })
    $environmentOverrides = @(Get-ChildItem Env: | Where-Object { $_.Name -like 'TF_VAR_*' -or $_.Name -like 'TF_CLI_ARGS*' })
    if (-not (Test-Path -LiteralPath $path -PathType Leaf) -or $overrides.Count -or $environmentOverrides.Count) {
        throw 'Effective inputs and model capacity unresolved: require explicit terraform.tfvars.json without HCL, auto-input, TF_VAR or TF_CLI_ARGS overrides. Preserve existing inputs and review their full effective plan separately. If terraform/terraform.tfvars.json is missing, this is a fresh clone: run -Stage bootstrap first in the working copy that keeps its state, then scripts/prepare-fresh-install.ps1 in a clean checkout (see docs/zero-to-first-reply.md).'
    }
    $inputs = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($inputs -isnot [System.Collections.IDictionary]) { throw 'Effective platform inputs must be a JSON object.' }
    $inputs
}

function Read-HclQuotedString([string]$Text, [ref]$Index, [ref]$Line) {
    $startLine = $Line.Value
    $i = $Index.Value + 1
    $len = $Text.Length
    $sb = [Text.StringBuilder]::new()
    $hasTemplate = $false
    while ($i -lt $len) {
        $ch = $Text[$i]
        if ($ch -eq '\') {
            if ($i + 1 -ge $len) { throw 'Model Router capacity unresolved: unclosed string escape in Terraform configuration.' }
            $esc = $Text[$i + 1]
            switch ($esc) {
                'n' { [void]$sb.Append("`n") }
                'r' { [void]$sb.Append("`r") }
                't' { [void]$sb.Append("`t") }
                '"' { [void]$sb.Append('"') }
                '\' { [void]$sb.Append('\') }
                default { [void]$sb.Append($esc) }
            }
            $i += 2
            continue
        }
        if ($ch -eq '"') {
            $Index.Value = $i + 1
            return [pscustomobject]@{ Type = 'String'; Value = $sb.ToString(); HasTemplate = $hasTemplate; Line = $startLine }
        }
        if ($ch -eq "`n") {
            throw 'Model Router capacity unresolved: unclosed quoted string in Terraform configuration.'
        }
        if (($ch -eq '$' -or $ch -eq '%') -and ($i + 1 -lt $len)) {
            $next = $Text[$i + 1]
            if ($next -eq $ch) {
                [void]$sb.Append($ch)
                $i += 2
                continue
            }
            if ($next -eq '{') {
                $hasTemplate = $true
                [void]$sb.Append($ch)
                [void]$sb.Append('{')
                $i += 2
                $depth = 1
                while ($i -lt $len -and $depth -gt 0) {
                    $ic = $Text[$i]
                    if ($ic -eq '"') {
                        $nestedIndex = $i
                        $null = Read-HclQuotedString $Text ([ref]$nestedIndex) $Line
                        $i = $nestedIndex
                        continue
                    }
                    if ($ic -eq '#' -or ($ic -eq '/' -and $i + 1 -lt $len -and $Text[$i + 1] -eq '/')) {
                        while ($i -lt $len -and $Text[$i] -ne "`n") { $i++ }
                        continue
                    }
                    if ($ic -eq '/' -and $i + 1 -lt $len -and $Text[$i + 1] -eq '*') {
                        $i += 2
                        $closed = $false
                        while ($i + 1 -lt $len) {
                            if ($Text[$i] -eq "`n") { $Line.Value++ }
                            if ($Text[$i] -eq '*' -and $Text[$i + 1] -eq '/') {
                                $i += 2
                                $closed = $true
                                break
                            }
                            $i++
                        }
                        if (-not $closed) { throw 'Model Router capacity unresolved: unclosed block comment in Terraform configuration.' }
                        continue
                    }
                    if ($ic -eq "`n") { $Line.Value++ }
                    elseif ($ic -eq '{') { $depth++ }
                    elseif ($ic -eq '}') { $depth-- }
                    $i++
                }
                if ($depth -ne 0) { throw 'Model Router capacity unresolved: unclosed template interpolation in Terraform configuration.' }
                continue
            }
        }
        [void]$sb.Append($ch)
        $i++
    }
    throw 'Model Router capacity unresolved: unclosed quoted string in Terraform configuration.'
}

function Get-HclTokens([string]$Text) {
    $tokens = [Collections.Generic.List[object]]::new()
    $i = 0
    $len = $Text.Length
    $line = 1
    while ($i -lt $len) {
        $ch = $Text[$i]
        if ($ch -eq ' ' -or $ch -eq "`t" -or $ch -eq "`r") { $i++; continue }
        if ($ch -eq "`n") { $line++; $i++; continue }
        if ($ch -eq '#' -or ($ch -eq '/' -and $i + 1 -lt $len -and $Text[$i + 1] -eq '/')) {
            while ($i -lt $len -and $Text[$i] -ne "`n") { $i++ }
            continue
        }
        if ($ch -eq '/' -and $i + 1 -lt $len -and $Text[$i + 1] -eq '*') {
            $i += 2
            $closed = $false
            while ($i + 1 -lt $len) {
                if ($Text[$i] -eq "`n") { $line++ }
                if ($Text[$i] -eq '*' -and $Text[$i + 1] -eq '/') {
                    $i += 2
                    $closed = $true
                    break
                }
                $i++
            }
            if (-not $closed) { throw 'Model Router capacity unresolved: unclosed block comment in Terraform configuration.' }
            continue
        }
        if ($ch -eq '<' -and $i + 1 -lt $len -and $Text[$i + 1] -eq '<') {
            $heredocMatch = [regex]::Match($Text.Substring($i), '\A<<(-?)([A-Za-z_][A-Za-z0-9_-]*)\r?\n')
            if ($heredocMatch.Success) {
                $startLine = $line
                $indented = $heredocMatch.Groups[1].Value -eq '-'
                $marker = $heredocMatch.Groups[2].Value
                $i += $heredocMatch.Length
                $line++
                $closed = $false
                while ($i -lt $len) {
                    $eol = $Text.IndexOf("`n", $i)
                    $rawLine = if ($eol -lt 0) { $Text.Substring($i) } else { $Text.Substring($i, $eol - $i) }
                    $trimmedLine = $rawLine.TrimEnd("`r")
                    $candidate = if ($indented) { $trimmedLine.TrimStart(' ', "`t") } else { $trimmedLine }
                    if ($eol -lt 0) { $i = $len } else { $i = $eol + 1; $line++ }
                    if ($candidate -ceq $marker) { $closed = $true; break }
                }
                if (-not $closed) { throw 'Model Router capacity unresolved: unclosed heredoc in Terraform configuration.' }
                $tokens.Add([pscustomobject]@{ Type = 'Heredoc'; Value = $marker; HasTemplate = $false; Line = $startLine })
                continue
            }
        }
        if ($ch -eq '"') {
            $tokens.Add((Read-HclQuotedString $Text ([ref]$i) ([ref]$line)))
            continue
        }
        if (($ch -ge 'A' -and $ch -le 'Z') -or ($ch -ge 'a' -and $ch -le 'z') -or $ch -eq '_') {
            $start = $i
            $i++
            while ($i -lt $len) {
                $nc = $Text[$i]
                if (($nc -ge 'A' -and $nc -le 'Z') -or ($nc -ge 'a' -and $nc -le 'z') -or ($nc -ge '0' -and $nc -le '9') -or $nc -eq '_' -or $nc -eq '-') {
                    $i++
                } else { break }
            }
            $tokens.Add([pscustomobject]@{ Type = 'Ident'; Value = $Text.Substring($start, $i - $start); HasTemplate = $false; Line = $line })
            continue
        }
        if ($ch -ge '0' -and $ch -le '9') {
            $numMatch = [regex]::Match($Text.Substring($i), '\A[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')
            $tokens.Add([pscustomobject]@{ Type = 'Number'; Value = $numMatch.Value; HasTemplate = $false; Line = $line })
            $i += $numMatch.Length
            continue
        }
        if ($i + 1 -lt $len) {
            $pair = $Text.Substring($i, 2)
            if ($pair -cin @('==', '!=', '<=', '>=', '=>', '&&', '||')) {
                $tokens.Add([pscustomobject]@{ Type = 'Symbol'; Value = $pair; HasTemplate = $false; Line = $line })
                $i += 2
                continue
            }
        }
        $tokens.Add([pscustomobject]@{ Type = 'Symbol'; Value = [string]$ch; HasTemplate = $false; Line = $line })
        $i++
    }
    return , $tokens.ToArray()
}

function Read-HclLiteral([object[]]$Tokens, [ref]$Index) {
    if ($Index.Value -ge $Tokens.Count) {
        throw 'Model Router capacity unresolved: unexpected end of Terraform default expression.'
    }
    $tok = $Tokens[$Index.Value]
    if ($tok.Type -ceq 'Ident') {
        $Index.Value++
        switch -CaseSensitive ($tok.Value) {
            'null' { return $null }
            'true' { return $true }
            'false' { return $false }
            default { throw 'Model Router capacity unresolved: default model_router_deployment must use static literals only.' }
        }
    }
    if ($tok.Type -ceq 'String') {
        if ($tok.HasTemplate) {
            throw 'Model Router capacity unresolved: default model_router_deployment cannot use template interpolation.'
        }
        $Index.Value++
        return $tok.Value
    }
    if ($tok.Type -ceq 'Number' -or ($tok.Type -ceq 'Symbol' -and $tok.Value -ceq '-')) {
        $sign = ''
        if ($tok.Type -ceq 'Symbol') {
            $sign = '-'
            $Index.Value++
            if ($Index.Value -ge $Tokens.Count -or $Tokens[$Index.Value].Type -cne 'Number') {
                throw 'Model Router capacity unresolved: invalid numeric literal in default model_router_deployment.'
            }
            $tok = $Tokens[$Index.Value]
        }
        $Index.Value++
        $raw = $sign + $tok.Value
        if ($raw -cmatch '^-?[0-9]+$') {
            [long]$parsedLong = 0
            if ([long]::TryParse($raw, [Globalization.NumberStyles]::Integer, [Globalization.CultureInfo]::InvariantCulture, [ref]$parsedLong)) {
                return $parsedLong
            }
        }
        [double]$parsedDouble = 0
        if ([double]::TryParse($raw, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$parsedDouble) -and [double]::IsFinite($parsedDouble)) {
            return $parsedDouble
        }
        throw 'Model Router capacity unresolved: invalid numeric literal in default model_router_deployment.'
    }
    if ($tok.Type -ceq 'Symbol' -and $tok.Value -ceq '[') {
        $Index.Value++
        $items = [Collections.Generic.List[object]]::new()
        while ($Index.Value -lt $Tokens.Count) {
            $next = $Tokens[$Index.Value]
            if ($next.Type -ceq 'Symbol' -and $next.Value -ceq ']') {
                $Index.Value++
                return , $items.ToArray()
            }
            $items.Add((Read-HclLiteral $Tokens $Index))
            if ($Index.Value -ge $Tokens.Count) { break }
            $sep = $Tokens[$Index.Value]
            if ($sep.Type -ceq 'Symbol' -and $sep.Value -ceq ',') {
                $Index.Value++
            } elseif ($sep.Type -ceq 'Symbol' -and $sep.Value -ceq ']') {
                continue
            } else {
                throw 'Model Router capacity unresolved: malformed list in default model_router_deployment.'
            }
        }
        throw 'Model Router capacity unresolved: unclosed list in default model_router_deployment.'
    }
    if ($tok.Type -ceq 'Symbol' -and $tok.Value -ceq '{') {
        $Index.Value++
        $map = [hashtable]::new([StringComparer]::Ordinal)
        while ($Index.Value -lt $Tokens.Count) {
            $next = $Tokens[$Index.Value]
            if ($next.Type -ceq 'Symbol' -and $next.Value -ceq '}') {
                $Index.Value++
                return $map
            }
            if ($next.Type -ceq 'Ident') {
                $key = $next.Value
            } elseif ($next.Type -ceq 'String' -and -not $next.HasTemplate) {
                $key = $next.Value
            } else {
                throw 'Model Router capacity unresolved: malformed attribute key in default model_router_deployment.'
            }
            if ($map.Contains($key)) {
                throw "Model Router capacity unresolved: duplicate attribute '$key' in default model_router_deployment."
            }
            $Index.Value++
            if ($Index.Value -ge $Tokens.Count -or $Tokens[$Index.Value].Type -cne 'Symbol' -or $Tokens[$Index.Value].Value -cnotin @('=', ':')) {
                throw 'Model Router capacity unresolved: expected assignment in default model_router_deployment object.'
            }
            $Index.Value++
            $value = Read-HclLiteral $Tokens $Index
            $valueEndLine = $Tokens[$Index.Value - 1].Line
            $map[$key] = $value
            if ($Index.Value -ge $Tokens.Count) { break }
            $sep = $Tokens[$Index.Value]
            if ($sep.Type -ceq 'Symbol' -and $sep.Value -ceq ',') {
                $Index.Value++
            } elseif ($sep.Type -ceq 'Symbol' -and $sep.Value -ceq '}') {
                continue
            } elseif ($sep.Line -gt $valueEndLine) {
                continue
            } else {
                throw 'Model Router capacity unresolved: malformed object entry in default model_router_deployment.'
            }
        }
        throw 'Model Router capacity unresolved: unclosed object in default model_router_deployment.'
    }
    throw 'Model Router capacity unresolved: default model_router_deployment must use static literals only.'
}

function Get-DefaultModelRouterDeployment([string]$Directory = $platformDir) {
    if (-not (Test-Path -LiteralPath $Directory -PathType Container)) {
        throw 'Model Router capacity unresolved: platform Terraform directory does not exist.'
    }
    $tfOverrides = @(Get-ChildItem -LiteralPath $Directory -File -Force | Where-Object {
            $_.Name -eq 'override.tf' -or $_.Name -like '*_override.tf' -or $_.Name -like '*.tf.json'
        })
    if ($tfOverrides.Count) {
        throw 'Model Router capacity unresolved: Terraform override or .tf.json files prevent resolving the default model_router_deployment.'
    }
    $blocks = [Collections.Generic.List[object]]::new()
    foreach ($file in @(Get-ChildItem -LiteralPath $Directory -Filter '*.tf' -File | Sort-Object Name)) {
        $tokens = Get-HclTokens (Get-Content -LiteralPath $file.FullName -Raw)
        $braceDepth = 0
        $bracketDepth = 0
        $parenDepth = 0
        for ($i = 0; $i -lt $tokens.Count; $i++) {
            $tok = $tokens[$i]
            if ($braceDepth -eq 0 -and $bracketDepth -eq 0 -and $parenDepth -eq 0 -and
                $tok.Type -ceq 'Ident' -and $tok.Value -ceq 'variable' -and
                $i + 2 -lt $tokens.Count -and
                $tokens[$i + 1].Type -ceq 'String' -and -not $tokens[$i + 1].HasTemplate -and
                $tokens[$i + 1].Value -ceq 'model_router_deployment' -and
                $tokens[$i + 2].Type -ceq 'Symbol' -and $tokens[$i + 2].Value -ceq '{') {
                $bodyStart = $i + 3
                $blockDepth = 1
                $j = $bodyStart
                while ($j -lt $tokens.Count -and $blockDepth -gt 0) {
                    if ($tokens[$j].Type -ceq 'Symbol') {
                        if ($tokens[$j].Value -ceq '{') { $blockDepth++ }
                        elseif ($tokens[$j].Value -ceq '}') { $blockDepth-- }
                    }
                    $j++
                }
                if ($blockDepth -ne 0) {
                    throw 'Model Router capacity unresolved: unclosed variable "model_router_deployment" block in Terraform configuration.'
                }
                $bodyEnd = $j - 2
                $bodyTokens = if ($bodyEnd -ge $bodyStart) { @($tokens[$bodyStart..$bodyEnd]) } else { @() }
                $blocks.Add($bodyTokens)
                $i = $j - 1
                continue
            }
            if ($tok.Type -ceq 'Symbol') {
                switch -CaseSensitive ($tok.Value) {
                    '{' { $braceDepth++ }
                    '}' { $braceDepth-- }
                    '[' { $bracketDepth++ }
                    ']' { $bracketDepth-- }
                    '(' { $parenDepth++ }
                    ')' { $parenDepth-- }
                }
            }
        }
    }
    if ($blocks.Count -ne 1) {
        throw 'Model Router capacity unresolved: model_router_deployment is omitted from terraform.tfvars.json and no single variable "model_router_deployment" declaration was found in terraform/*.tf.'
    }
    $body = $blocks[0]
    $dBrace = 0
    $dBracket = 0
    $dParen = 0
    $defaultCount = 0
    $defaultValue = $null
    for ($i = 0; $i -lt $body.Count; $i++) {
        $tok = $body[$i]
        $atStatementStart = ($i -eq 0) -or ($body[$i - 1].Line -lt $tok.Line)
        if ($dBrace -eq 0 -and $dBracket -eq 0 -and $dParen -eq 0 -and $atStatementStart -and
            $tok.Type -ceq 'Ident' -and $tok.Value -ceq 'default' -and
            $i + 1 -lt $body.Count -and $body[$i + 1].Type -ceq 'Symbol' -and $body[$i + 1].Value -ceq '=') {
            $pos = $i + 2
            $defaultValue = Read-HclLiteral $body ([ref]$pos)
            $endLine = $body[$pos - 1].Line
            if ($pos -lt $body.Count -and $body[$pos].Line -le $endLine) {
                throw 'Model Router capacity unresolved: trailing tokens after default model_router_deployment expression.'
            }
            $defaultCount++
            $i = $pos - 1
            continue
        }
        if ($tok.Type -ceq 'Symbol') {
            switch -CaseSensitive ($tok.Value) {
                '{' { $dBrace++ }
                '}' { $dBrace-- }
                '[' { $dBracket++ }
                ']' { $dBracket-- }
                '(' { $dParen++ }
                ')' { $dParen-- }
            }
        }
    }
    if ($defaultCount -ne 1) {
        throw 'Model Router capacity unresolved: variable "model_router_deployment" must declare a single static default when omitted from terraform.tfvars.json.'
    }
    if ($null -eq $defaultValue) { return $null }
    # Preserve array values without pipeline unrolling so default = [] or [{...}] stays rejected as non-object.
    return , $defaultValue
}

function Resolve-ModelRouterQuotaRequirement(
    [object]$Router,
    [System.Collections.IDictionary]$Inputs,
    [string]$VariableName = 'model_router_deployment',
    [string]$DefaultDeploymentName = 'model-router',
    [string[]]$ExtraUsedNames = @(),
    [switch]$AllowOmittedModels
) {
    if ($Router -isnot [System.Collections.IDictionary]) {
        throw "Model Router capacity unresolved: $VariableName must be a JSON object or null."
    }
    $allowedKeys = @('deployment_name', 'sku_name', 'capacity', 'routing_mode', 'models')
    $unknownKeys = @($Router.Keys | Where-Object { $_ -cnotin $allowedKeys })
    if ($unknownKeys.Count) {
        throw "Model Router capacity unresolved: unsupported $VariableName attribute(s): $($unknownKeys -join ', ')."
    }
    if (-not $Router.Contains('sku_name') -or $Router['sku_name'] -isnot [string] -or
        $Router['sku_name'] -cnotin @('GlobalStandard', 'DataZoneStandard')) {
        throw "Model Router capacity unresolved: supply explicit sku_name (GlobalStandard or DataZoneStandard) for $VariableName."
    }
    if (-not $Router.Contains('capacity')) {
        throw "Model Router capacity unresolved: supply a positive whole capacity for $VariableName."
    }
    $capacity = $Router['capacity']
    if ($capacity -isnot [ValueType] -or $capacity -is [bool] -or
        -not [double]::IsFinite([double]$capacity) -or $capacity -le 0 -or
        [math]::Floor($capacity) -ne $capacity) {
        throw "Model Router capacity unresolved: supply a positive whole capacity for $VariableName."
    }
    $deploymentName = $DefaultDeploymentName
    if ($Router.Contains('deployment_name') -and $null -ne $Router['deployment_name']) {
        $deploymentName = $Router['deployment_name']
        if ($deploymentName -isnot [string] -or $deploymentName -cnotmatch '^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$') {
            throw "Model Router capacity unresolved: $VariableName.deployment_name must be a valid deployment name."
        }
    }
    $usedNames = [Collections.Generic.List[string]]::new()
    if ($null -ne $Inputs.model_deployment -and $Inputs.model_deployment.Contains('deployment_name') -and $Inputs.model_deployment['deployment_name'] -is [string]) {
        $usedNames.Add($Inputs.model_deployment['deployment_name'])
    }
    foreach ($extraName in $Inputs.additional_model_deployments.Keys) {
        $usedNames.Add([string]$extraName)
    }
    foreach ($extraName in $ExtraUsedNames) {
        if ($extraName) { $usedNames.Add($extraName) }
    }
    if (@($usedNames | Where-Object { $_ -ieq $deploymentName }).Count) {
        throw "Model Router capacity unresolved: $VariableName.deployment_name must be case-insensitively distinct from other configured deployment names."
    }
    if ($Router.Contains('routing_mode') -and $null -ne $Router['routing_mode']) {
        if ($Router['routing_mode'] -isnot [string] -or $Router['routing_mode'] -cnotin @('balanced', 'cost', 'quality')) {
            throw "Model Router capacity unresolved: $VariableName.routing_mode must be balanced, cost, or quality."
        }
    }
    $hasModels = $Router.Contains('models') -and $null -ne $Router['models']
    if (-not $hasModels) {
        if (-not $AllowOmittedModels) {
            throw "Model Router capacity unresolved: $VariableName.models must be a nonempty list of model objects."
        }
    } else {
        if ($Router['models'] -is [string] -or $Router['models'] -isnot [System.Collections.IList] -or
            $Router['models'].Count -eq 0) {
            throw "Model Router capacity unresolved: $VariableName.models must be a nonempty list of model objects."
        }
        $seenModels = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
        foreach ($entry in $Router['models']) {
            if ($entry -isnot [System.Collections.IDictionary]) {
                throw "Model Router capacity unresolved: each entry in $VariableName.models must be an object with format, name, and version."
            }
            $badModelKeys = @($entry.Keys | Where-Object { $_ -cnotin @('format', 'name', 'version') })
            if ($badModelKeys.Count) {
                throw "Model Router capacity unresolved: each entry in $VariableName.models must contain only format, name, and version."
            }
            foreach ($field in 'format', 'name', 'version') {
                if (-not $entry.Contains($field) -or $entry[$field] -isnot [string] -or
                    $entry[$field].Length -eq 0 -or $entry[$field].Trim() -cne $entry[$field]) {
                    throw "Model Router capacity unresolved: each entry in $VariableName.models must have nonblank format, name, and version without surrounding whitespace."
                }
            }
            $modelKey = ConvertTo-Json -InputObject @($entry['format'].ToLowerInvariant(), $entry['name'].ToLowerInvariant(), $entry['version'].ToLowerInvariant()) -Compress
            if (-not $seenModels.Add($modelKey)) {
                throw "Model Router capacity unresolved: $VariableName.models must contain unique entries."
            }
        }
    }
    [pscustomobject]@{
        Name           = "OpenAI.$($Router['sku_name']).ModelRouter"
        Capacity       = [long]$capacity
        DeploymentName = $deploymentName
    }
}

function Get-ModelQuotaRequirements {
    $inputs = Get-ExplicitPlatformInputs
    if ($inputs.subscription_id -ne $Subscription -or $inputs.location -ne $Location) {
        throw 'Quota subscription and location must match the effective JSON platform inputs.'
    }
    foreach ($name in 'model_deployment', 'additional_model_deployments') {
        if (-not $inputs.Contains($name)) { throw "Model capacity unresolved: explicitly set $name in terraform.tfvars.json." }
    }
    if (($null -ne $inputs.model_deployment -and $inputs.model_deployment -isnot [System.Collections.IDictionary]) -or
        $inputs.additional_model_deployments -isnot [System.Collections.IDictionary]) {
        throw 'Model capacity unresolved: primary and additional deployments must be JSON objects (or null for model_deployment when Model Router is enabled).'
    }
    $totals = @{}
    $fixedDeployments = @()
    if ($null -ne $inputs.model_deployment) { $fixedDeployments += $inputs.model_deployment }
    $fixedDeployments += @($inputs.additional_model_deployments.Values)
    foreach ($model in $fixedDeployments) {
        if ($model -isnot [System.Collections.IDictionary] -or
            $model.format -cne 'OpenAI' -or $model.sku_name -cnotin @('Standard', 'GlobalStandard', 'DataZoneStandard') -or
            $model.name -cnotmatch '^[a-z0-9][a-z0-9.-]+$' -or
            $model.capacity -isnot [ValueType] -or $model.capacity -is [bool] -or
            -not [double]::IsFinite([double]$model.capacity) -or
            $model.capacity -le 0 -or [math]::Floor($model.capacity) -ne $model.capacity) {
            throw 'Model capacity unresolved: supply explicit OpenAI model name, supported standard SKU, and positive whole capacity for every deployment.'
        }
        $quota = "OpenAI.$($model.sku_name).$($model.name)" -replace '-', ''
        if (-not $totals.Contains($quota)) { $totals[$quota] = 0 }
        $totals[$quota] += $model.capacity
    }
    $router = $null
    if ($inputs.Contains('model_router_deployment')) {
        $router = $inputs['model_router_deployment']
    } else {
        $router = Get-DefaultModelRouterDeployment
    }
    $primaryRouterNames = @()
    if ($null -ne $router) {
        $routerRequirement = Resolve-ModelRouterQuotaRequirement $router $inputs
        if (-not $totals.Contains($routerRequirement.Name)) { $totals[$routerRequirement.Name] = 0 }
        $totals[$routerRequirement.Name] += $routerRequirement.Capacity
        $primaryRouterNames = @($routerRequirement.DeploymentName)
    }
    if ($totals.Count -eq 0) {
        throw 'Model capacity unresolved: configure model_router_deployment, model_deployment, or additional_model_deployments.'
    }
    if ($inputs.Contains('model_router_triage_deployment') -and $null -ne $inputs['model_router_triage_deployment']) {
        $triageRequirement = Resolve-ModelRouterQuotaRequirement $inputs['model_router_triage_deployment'] $inputs `
            -VariableName 'model_router_triage_deployment' -DefaultDeploymentName 'model-router-triage' `
            -ExtraUsedNames $primaryRouterNames -AllowOmittedModels
        if (-not $totals.Contains($triageRequirement.Name)) { $totals[$triageRequirement.Name] = 0 }
        $totals[$triageRequirement.Name] += $triageRequirement.Capacity
    }
    foreach ($quota in ($totals.Keys | Sort-Object)) {
        [pscustomobject]@{ Name = $quota; Capacity = $totals[$quota] }
    }
}

function Assert-ModelQuota([object[]]$Requirements, [object[]]$Usage) {
    foreach ($requirement in $Requirements) {
        $entries = @($Usage | Where-Object { ($_.name.value -replace '-', '') -eq $requirement.Name })
        if ($entries.Count -ne 1 -or $entries[0].limit -isnot [ValueType] -or $entries[0].limit -is [bool] -or
            $entries[0].currentValue -isnot [ValueType] -or $entries[0].currentValue -is [bool]) {
            throw "Model capacity unresolved: expected one numeric quota entry for $($requirement.Name)."
        }
        $free = $entries[0].limit - $entries[0].currentValue
        if ($free -lt $requirement.Capacity) {
            throw "$($requirement.Name) has $free units free; effective Terraform inputs request $($requirement.Capacity)."
        }
        if ($requirement.Name -like '*.ModelRouter') {
            Write-Host "$($requirement.Name): $free units free; configured capacity $($requirement.Capacity). Regional model-version availability, routed-model support, and routing-mode configuration are verified at apply time by Terraform's model-router module."
        } else {
            Write-Host "$($requirement.Name): $free units free; configured capacity $($requirement.Capacity). Availability and model-version support still require separate verification."
        }
    }
}

function Assert-RunnerInputs {
    if (-not $ApproveSharedEgress -or -not $RunnerNatGatewayName) {
        throw 'Runner requires -RunnerNatGatewayName for an existing reviewed NAT gateway and -ApproveSharedEgress. Platform defaults create no NAT gateway or jumpbox.'
    }
    foreach ($name in 'RegistryPrivateEndpointIps', 'FoundryPrivateEndpointIps', 'StateBackendPrivateEndpointIps') {
        $addresses = (Get-Variable -Name $name).Value
        if (-not $addresses.Count) { throw "Runner requires explicit -$name; no private endpoint exception is inferred." }
        foreach ($address in $addresses) {
            $ip = $null
            if ($address -notmatch '^\d{1,3}(\.\d{1,3}){3}$' -or
                -not [Net.IPAddress]::TryParse($address, [ref]$ip) -or -not (Test-PrivateAddress $address)) {
                throw "$name must contain individual RFC1918 IPv4 addresses, not public IPs, CIDRs or hostnames."
            }
        }
    }
    $existingPath = Join-Path $runnerDir 'dev.tfvars'
    if (Test-Path -LiteralPath $existingPath) {
        if ((Get-TfvarsValue $existingPath 'nat_gateway_name') -ne $RunnerNatGatewayName) {
            throw 'Existing runner inputs disagree with the selected NAT gateway; they are never overwritten.'
        }
        $text = Get-Content -LiteralPath $existingPath -Raw
        foreach ($setting in @{
                registry_private_endpoint_ips = $RegistryPrivateEndpointIps
                foundry_private_endpoint_ips = $FoundryPrivateEndpointIps
                state_backend_private_endpoint_ips = $StateBackendPrivateEndpointIps
            }.GetEnumerator()) {
            $match = [regex]::Match($text, "(?m)^\s*$($setting.Key)\s*=\s*(\[[^\]]*\])")
            if (-not $match.Success) { throw "Existing runner inputs lack an explicit $($setting.Key) list." }
            $existing = @($match.Groups[1].Value | ConvertFrom-Json)
            if (Compare-Object @($existing | Sort-Object -Unique) @($setting.Value | Sort-Object -Unique)) {
                throw "Existing runner $($setting.Key) differs from the reviewed endpoint allowlist; no change was inferred."
            }
        }
    }
}

function Assert-ExistingRunnerNat([string]$Group) {
    $nat = Get-Native 'az' @('network', 'nat', 'gateway', 'show', '--subscription', $Subscription,
        '--resource-group', $Group, '--name', $RunnerNatGatewayName, '--output', 'json', '--only-show-errors') | ConvertFrom-Json
    if ($nat.name -ne $RunnerNatGatewayName -or $nat.provisioningState -ne 'Succeeded' -or
        (@($nat.publicIpAddresses | Where-Object { $_.id }).Count + @($nat.publicIpPrefixes | Where-Object { $_.id }).Count) -eq 0) {
        throw 'The explicitly selected NAT gateway must already be provisioned with approved egress. No egress resource will be created automatically.'
    }
}

function Test-Preflight([string[]]$Selected) {
    $problems = [Collections.Generic.List[string]]::new()
    $requirements = @(Get-ModelQuotaRequirements)
    foreach ($tool in @('az', $TerraformCommand)) {
        if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { $problems.Add("$tool is not installed or not on PATH.") }
    }
    if ($problems.Count) { throw ($problems -join "`n") }
    $version = (& $TerraformCommand version -json | ConvertFrom-Json).terraform_version
    if ($version -notmatch '^1\.16\.(\d+)$' -or [int]$Matches[1] -lt 4) { $problems.Add("Terraform $version found; the roots need ~> 1.16.4 (1.16.4 or a later 1.16 patch).") }
    if (@($Selected) -contains 'image' -and -not (Get-Command docker -ErrorAction SilentlyContinue)) { $problems.Add('docker is needed to build the image.') }
    if (@($Selected) -match '^(verify|agents)$' -and -not (Get-PythonCommand)) { $problems.Add('python or python3 is needed to verify and publish agents.') }
    if (@($Selected) -contains 'runner') { Assert-RunnerInputs }
    if (@($Selected) -contains 'identity' -and -not $env:GITHUB_TOKEN -and -not (Get-Command gh -ErrorAction SilentlyContinue)) {
        $problems.Add('The identity stage needs GITHUB_TOKEN or the gh CLI signed in with repo admin rights.')
    }

    $signedIn = & az account show --subscription $Subscription --query id --output tsv --only-show-errors 2>$null
    if ($LASTEXITCODE -ne 0 -or "$signedIn".Trim() -ne $Subscription) {
        $problems.Add("Not signed in to subscription $Subscription. Run az login, then az account set --subscription $Subscription.")
    } else {
        $registered = @(& az provider list --subscription $Subscription --query "[?registrationState=='Registered'].namespace" --output tsv --only-show-errors)
        $missing = @($requiredProviders | Where-Object { $registered -notcontains $_ })
        if ($missing) {
            $problems.Add("Resource providers not registered: $($missing -join ', '). Register with: az provider register --subscription $Subscription --namespace <name>")
        }
        # A warning, not a failure: only the Lab's optional monthly budget alert (lab_budget) needs it.
        if ($registered -notcontains 'Microsoft.Consumption') {
            Write-Warning "Microsoft.Consumption is not registered, so the Lab's optional monthly budget alert (lab_budget) can't be created. Register with: az provider register --subscription $Subscription --namespace Microsoft.Consumption"
        }
        $usage = Get-Native 'az' @('cognitiveservices', 'usage', 'list', '--location', $Location, '--subscription', $Subscription, '--output', 'json', '--only-show-errors') | ConvertFrom-Json
        Assert-ModelQuota $requirements @($usage)
    }
    if ($problems.Count) { throw ($problems -join "`n") }
    if (@($requirements | Where-Object { $_.Name -like '*.ModelRouter' }).Count) {
        Write-Host "Preflight passed for the effective platform model and Model Router inputs. Regional routed-model availability and routing-mode support are verified at apply time by Terraform's model-router module; private connectivity, model-version availability, publication permissions, and a functioning demo still require separate verification."
    } else {
        Write-Host 'Preflight passed for the explicit fixed-model inputs. This does not verify private connectivity, model-version availability, publication permissions, or a functioning demo.'
    }
}

function Invoke-BootstrapStage {
    Assert-StageSelection @('bootstrap')
    Assert-BackendSelection
    Write-NewFile (Join-Path $bootstrapDir 'dev.tfvars') "subscription_id = `"$Subscription`"`nlocation        = `"$Location`"`nresource_group_name = `"$StateResourceGroup`"`nstorage_account_name = `"$StateAccount`"`ncontainer_name = `"$StateContainer`"`n"
    Invoke-Native $TerraformCommand @("-chdir=$bootstrapDir", 'init', '-input=false')
    Invoke-ReviewedApply $bootstrapDir 'bootstrap' @('-var-file=dev.tfvars')
    if (-not $script:PlanOnlyStopped) {
        Write-Host ("State backend ready. Record the zone ID with 'terraform -chdir=terraform/bootstrap output -raw blob_private_dns_zone_id'. " +
            "Prepare inputs in a separate clean checkout, then run ./deploy.ps1 -Subscription '<subscription-id>' -Location '<region>' -Stage preflight there. " +
            "Use an approved private host for remote-state plans and applies. The initial local-state platform exception and migration require separate approval (docs/zero-to-first-reply.md).")
    }
}

function Invoke-PlatformStage {
    $zone = $null
    $overlayPath = Join-Path $platformDir 'terraform.tfvars'
    $jsonInputs = Join-Path $platformDir 'terraform.tfvars.json'
    if (Test-Path -LiteralPath $jsonInputs) {
        $inputs = Get-ExplicitPlatformInputs
        if ($inputs.subscription_id -ne $Subscription -or $inputs.location -ne $Location -or
            $inputs.base_name -ne $BaseName -or $inputs.environment -ne $Environment) {
            throw 'The selected subscription, location, base name, and environment must match the JSON platform inputs.'
        }
        if ($BlobPrivateDnsZoneId -and $inputs.blob_private_dns_zone_id -ne $BlobPrivateDnsZoneId) {
            throw 'Existing JSON inputs are never overwritten. Shared DNS migration requires separate review.'
        }
        Initialize-PlatformRoot
        Invoke-ReviewedApply $platformDir 'platform' -PlanCheck ${function:Assert-PlatformPlanKeepsExistingGroup}
        return
    }
    Initialize-PlatformRoot
    if (-not (Test-Path -LiteralPath $overlayPath)) {
        $state = Get-Native $TerraformCommand @("-chdir=$platformDir", 'show', '-json') | ConvertFrom-Json
        if (-not $state -or $state.format_version -ne '1.0') {
            throw 'Could not establish the platform state format. No DNS ownership change was inferred.'
        }
        if ($state.values) {
            if ($BlobPrivateDnsZoneId) { throw 'Existing platform state requires the explicit shared DNS migration in terraform/bootstrap/README.md.' }
            throw 'Existing platform state found without terraform.tfvars. Restore its reviewed inputs before deploying; no DNS ownership change was inferred.'
        }
        $zone = if ($BlobPrivateDnsZoneId) { $BlobPrivateDnsZoneId } else {
            Get-Native $TerraformCommand @("-chdir=$bootstrapDir", 'output', '-raw', 'blob_private_dns_zone_id')
        }
        if ($zone -notmatch '^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[^/]+/providers/Microsoft.Network/privateDnsZones/privatelink\.blob\.core\.windows\.net$') {
            throw 'Bootstrap did not provide a valid blob DNS zone ID. Apply bootstrap first, or pass -BlobPrivateDnsZoneId for an approved shared zone.'
        }
        if ($zone.Split('/')[2] -ne $Subscription) { throw 'The shared blob DNS zone must be in the chosen subscription.' }
    } elseif ($BlobPrivateDnsZoneId -and (Get-TfvarsValue $overlayPath 'blob_private_dns_zone_id') -ne $BlobPrivateDnsZoneId) {
        throw 'An existing terraform.tfvars is never overwritten. Adopt the shared DNS zone explicitly using terraform/bootstrap/README.md, then set blob_private_dns_zone_id in the existing inputs.'
    } else {
        Write-Host 'Keeping existing platform inputs. Shared DNS adoption is a separate reviewed migration (terraform/bootstrap/README.md).'
    }
    $overlay = "subscription_id = `"$Subscription`"`nlocation        = `"$Location`"`n"
    if ($zone) { $overlay += "blob_private_dns_zone_id = `"$zone`"`n" }
    $overlay += "base_name       = `"$BaseName`"`nenvironment     = `"$Environment`"`n"
    # New installs only: moving these on an existing install replaces its management network.
    $overlay += "jumpbox_location = `"$Location`"`napi_management_location = `"$Location`"`n"
    # Recommended hardening for new installs (terraform/README.md, "Hardening options").
    $overlay += "log_analytics_daily_quota_gb = 1`nenable_jumpbox_subnet_nsg = true`nenable_private_endpoints_subnet_nsg = true`nenable_agent_services_subnet_nsg = true`n"
    Write-NewFile $overlayPath $overlay
    Invoke-ReviewedApply $platformDir 'platform' -PlanCheck ${function:Assert-PlatformPlanKeepsExistingGroup}
}

function Invoke-RunnerStage {
    Assert-RunnerInputs
    Initialize-PlatformRoot
    $group = Get-Native $TerraformCommand @("-chdir=$platformDir", 'output', '-raw', 'resource_group_name')
    $network = Get-Native $TerraformCommand @("-chdir=$platformDir", 'output', '-raw', 'management_virtual_network_name')
    Assert-ExistingRunnerNat $group
    $runnerVarsPath = Join-Path $runnerDir 'dev.tfvars'
    if (-not (Test-Path -LiteralPath $runnerVarsPath)) {
        Write-NewFile $runnerVarsPath @"
subscription_id      = "$Subscription"
resource_group_name  = "$group"
virtual_network_name = "$network"
nat_gateway_name     = "$RunnerNatGatewayName"
base_name            = "$BaseName"
environment          = "$Environment"
admin_ssh_public_key = "$(Get-RunnerSshPublicKey)"
registry_private_endpoint_ips = $(@($RegistryPrivateEndpointIps) | ConvertTo-Json -Compress -AsArray)
foundry_private_endpoint_ips = $(@($FoundryPrivateEndpointIps) | ConvertTo-Json -Compress -AsArray)
state_backend_private_endpoint_ips = $(@($StateBackendPrivateEndpointIps) | ConvertTo-Json -Compress -AsArray)
"@
    }
    Initialize-Backend $runnerDir "ai-foundry/runner-$Environment.tfstate"
    Invoke-ReviewedApply $runnerDir 'runner' @('-var-file=dev.tfvars', '-var=approve_shared_egress=true')
}

function Invoke-IdentityStage {
    Initialize-GitHubToken
    $account = Get-StateAccount
    $reviewers = if ($RecordingReviewerId) { @($RecordingReviewerId) } else { @(Get-Native 'gh' @('api', 'user', '--jq', '.id')) }
    if ($reviewers -notmatch '^\d+$') { throw '-RecordingReviewerId must be numeric GitHub user IDs.' }
    Write-NewFile (Join-Path $identityDir 'dev.tfvars') @"
subscription_id   = "$Subscription"
github_repository = "$(Get-GitHubRepositoryName)"

lab_state      = $(New-StateObject $account "ai-foundry/workbench-$Environment.tfstate")
runner_state   = $(New-StateObject $account "ai-foundry/runner-$Environment.tfstate")
platform_state = $(New-StateObject $account "ai-foundry/$Environment.tfstate")

recording_reviewer_user_ids = [$($reviewers -join ', ')]
"@
    Initialize-Backend $identityDir "ai-foundry/identity-$Environment.tfstate"
    Invoke-ReviewedApply $identityDir 'identity' @('-var-file=dev.tfvars')
}

function Initialize-LabRoot {
    $account = Get-StateAccount
    $jsonPath = Join-Path $labDir 'dev.tfvars.json'
    if (Test-Path -LiteralPath $jsonPath) {
        if (Test-Path -LiteralPath (Join-Path $labDir 'dev.tfvars')) { throw 'Both HCL and JSON Lab inputs exist; resolve their ownership explicitly.' }
        $inputs = Get-Content -LiteralPath $jsonPath -Raw | ConvertFrom-Json -AsHashtable
        $state = $inputs.platform_state
        if ($inputs.subscription_id -ne $Subscription -or $state.subscription_id -ne $Subscription -or
            $state.resource_group_name -ne $StateResourceGroup -or $state.storage_account_name -ne $account -or
            $state.container_name -ne $StateContainer -or $state.key -ne "ai-foundry/$Environment.tfstate") {
            throw 'Lab JSON platform_state must match the explicit backend selection and environment.'
        }
        Initialize-Backend $labDir "ai-foundry/workbench-$Environment.tfstate"
        return
    }
    $registry = Get-RegistryName $Subscription $BaseName $Environment
    Write-NewFile (Join-Path $labDir 'dev.tfvars') @"
subscription_id = "$Subscription"
registry_name   = "$registry"

platform_state = {
  subscription_id      = "$Subscription"
  resource_group_name  = "$StateResourceGroup"
  storage_account_name = "$account"
  container_name       = "$StateContainer"
  key                  = "ai-foundry/$Environment.tfstate"
}
"@
    Initialize-Backend $labDir "ai-foundry/workbench-$Environment.tfstate"
}

function Get-LabModuleResources([object]$Module, [bool]$IsRoot = $true) {
    if ($Module -isnot [System.Collections.IDictionary]) { throw 'Lab state module must be a JSON object; foundation safety is unresolved.' }
    if ($IsRoot) {
        if ($Module.Contains('address') -and $Module.address -cne '') { throw 'Lab state root module has an unexpected address.' }
        $prefix = ''
    } else {
        if ($Module.address -isnot [string] -or -not $Module.address.StartsWith('module.')) { throw 'Lab state child module must have a module address.' }
        $prefix = "$($Module.address)."
    }
    if ($Module.Contains('resources')) {
        if ($Module.resources -isnot [array]) { throw 'Lab state resources must be a JSON array; foundation safety is unresolved.' }
        foreach ($resource in $Module.resources) {
            if ($resource -isnot [System.Collections.IDictionary] -or
                $resource.mode -cnotin @('managed', 'data') -or
                $resource.type -isnot [string] -or $resource.type -cnotmatch '^[a-z][a-z0-9_]+$' -or
                $resource.name -isnot [string] -or $resource.name -cnotmatch '^[A-Za-z_][A-Za-z0-9_-]*$' -or
                $resource.address -isnot [string]) {
                throw 'Lab state resource identity is malformed; foundation safety is unresolved.'
            }
            $dataPrefix = if ($resource.mode -eq 'data') { 'data.' } else { '' }
            $expected = "$prefix$dataPrefix$($resource.type).$($resource.name)"
            if ($resource.address -cnotmatch "^$([regex]::Escape($expected))(\[([0-9]+|""([^""\\]|\\.)*"")\])?$") {
                throw 'Lab state resource address disagrees with its identity; foundation safety is unresolved.'
            }
            $resource
        }
    }
    if ($Module.Contains('child_modules')) {
        if ($Module.child_modules -isnot [array]) { throw 'Lab state child_modules must be a JSON array; foundation safety is unresolved.' }
        foreach ($child in $Module.child_modules) { Get-LabModuleResources $child $false }
    }
}

function Test-LabAppExists {
    # state list exits 1 for an absent snapshot; show -json distinguishes that
    # confirmed empty result from a failed backend read without parsing stderr.
    $state = Get-Native $TerraformCommand @("-chdir=$labDir", 'show', '-json') | ConvertFrom-Json -AsHashtable -NoEnumerate
    if ($state -isnot [System.Collections.IDictionary] -or $state.format_version -isnot [string] -or $state.format_version -cne '1.0') {
        throw 'Lab state must have the supported JSON state format; foundation safety is unresolved.'
    }
    if (@($state.Keys | Where-Object { $_ -cnotin @('format_version', 'terraform_version', 'values', 'checks') }).Count) {
        throw 'Lab state contains unexpected fields; foundation safety is unresolved.'
    }
    if (-not $state.Contains('values')) {
        if ($state.Count -ne 1) { throw 'Lab state is not a confirmed empty snapshot; foundation safety is unresolved.' }
        return $false
    }
    if ($state.values -isnot [System.Collections.IDictionary] -or -not $state.values.Contains('root_module')) {
        throw 'Lab state values must contain a structured root module; foundation safety is unresolved.'
    }
    $resources = @(Get-LabModuleResources $state.values.root_module)
    @($resources | Where-Object { $_.mode -eq 'managed' -and $_.type -eq 'azurerm_container_app' }).Count -gt 0
}

function Invoke-LabFoundationStage {
    Initialize-LabRoot
    if (Test-LabAppExists) {
        Write-Host 'The Lab app already exists. Skipping foundation; bootstrap_only must never run against an existing app.'
        return
    }
    Invoke-ReviewedApply $labDir 'lab-foundation' @("-var-file=$(Get-LabInputFile)", '-var=bootstrap_only=true')
}

function Invoke-ImageStage {
    $auto = Join-Path $labDir 'image.auto.tfvars'
    $existing = Get-TfvarsValue $auto 'image_digest'
    if ($existing -match '^sha256:[a-f0-9]{64}$' -and -not $Tag) {
        Write-Host "Using the existing image digest in image.auto.tfvars. Pass -Tag to build a new one."
        return
    }
    $registry = Get-TfvarsValue (Join-Path $labDir 'dev.tfvars') 'registry_name'
    if (Test-Path -LiteralPath (Join-Path $labDir 'dev.tfvars.json')) {
        $registry = (Get-Content -LiteralPath (Join-Path $labDir 'dev.tfvars.json') -Raw | ConvertFrom-Json).registry_name
    }
    if (-not $registry) { $registry = Get-RegistryName $Subscription $BaseName $Environment }
    if (-not (Test-PrivateHost "$registry.azurecr.io")) {
        throw "This host can't reach the private registry $registry. Run the image stage from the private runner or jumpbox."
    }
    $releaseTag = if ($Tag) { $Tag } else { 'deploy-' + (Get-Date -Format 'yyyyMMddHHmmss') }
    $build = Join-Path $PSScriptRoot 'workbench/scripts/build.ps1'
    $lines = & $build -Private -Subscription $Subscription -Registry $registry -Tag $releaseTag | ForEach-Object { Write-Host $_; $_ }
    $digest = Get-ImageDigest @($lines)
    if (Test-Path -LiteralPath $auto) { Remove-Item -LiteralPath $auto -Force }
    Write-NewFile $auto "image_digest = `"$digest`"`n"
}

function Invoke-LabStage {
    if (-not (Get-TfvarsValue (Join-Path $labDir 'image.auto.tfvars') 'image_digest')) {
        throw 'No image digest. Run -Stage image first.'
    }
    Initialize-LabRoot
    Invoke-ReviewedApply $labDir 'lab' @("-var-file=$(Get-LabInputFile)")
}

function Invoke-PrivateCheck([string]$Path, [string]$Url, [bool]$SkipAgentCall, [bool]$SignedOut = $false) {
    # A hashtable binds by parameter name; an array of '-Name' strings would bind positionally.
    $parameters = @{ BaseUrl = $Url }
    if ($SkipAgentCall) { $parameters.SkipAgentCall = $true }
    if ($SignedOut) { $parameters.SignedOut = $true }
    & $Path @parameters
}

function Invoke-VerifyStage {
    Initialize-LabRoot
    $url = Get-Native $TerraformCommand @("-chdir=$labDir", 'output', '-raw', 'private_url')
    $hostName = ([Uri]$url).Host
    if (-not (Test-PrivateHost $hostName)) { throw "$hostName doesn't resolve to a private address from this host. Run verify from the private network." }
    # A Lab applied before this output existed has no answer; verify it the old way.
    $signIn = $false
    try { $signIn = "$(Get-Native $TerraformCommand @("-chdir=$labDir", 'output', '-raw', 'entra_sign_in_enabled'))".Trim() -eq 'true' } catch { $signIn = $false }
    if ($signIn) {
        if ($IncludeAgentCall) {
            throw ('The Lab requires Microsoft Entra sign-in, so the billable agent check cannot run from here. Sign in with a browser ' +
                'on the private host, or run verify_private.py --loopback inside the container (docs/lab-deployment.md#7-verify-the-deployed-application).')
        }
        Invoke-PrivateCheck (Join-Path $PSScriptRoot 'workbench/scripts/test-private.ps1') $url $true $true
        Write-Host "Sign-in is enforced. Next, open $url from the private host, sign in, and check Chat and saved chats (docs/lab-deployment.md#7-verify-the-deployed-application)."
        return
    }
    if ($IncludeAgentCall -and -not (Confirm-Apply 'one billable sample agent request')) {
        throw 'The billable agent call was not approved.'
    }
    Invoke-PrivateCheck (Join-Path $PSScriptRoot 'workbench/scripts/test-private.ps1') $url (-not $IncludeAgentCall)
}

function Invoke-AgentsStage {
    if (-not $Agent) { throw 'Name the hosted agents to publish with -Agent (for example flagship for all four Lab flagship agents, an individual flagship ID such as customer-support-escalation, or basic-responses-agent; if publishing a custom coordinator profile, publish its specialists first). Publishing is billable and changes routing.' }
    $hostPython = Get-PythonCommand
    if (-not $hostPython) { throw 'python or python3 is needed to publish agents.' }
    Initialize-PlatformRoot
    $endpoint = Get-Native $TerraformCommand @("-chdir=$platformDir", 'output', '-raw', 'foundry_project_endpoint')
    if ($AgentModel) {
        $model = $AgentModel
        Write-Host 'Using the explicitly selected model deployment for agent publication.'
    } else {
        # A null or older Router output may be omitted from Terraform state. Do not log the JSON,
        # which can include other sensitive outputs.
        $selection = Get-AgentModelFromOutputs (Get-Native $TerraformCommand @("-chdir=$platformDir", 'output', '-json'))
        $model = $selection.Name
        if ($selection.Source -eq 'router') {
            Write-Host 'Using the platform Model Router output for agent publication.'
        } else {
            Write-Host 'No Model Router output is present; using the platform fixed-model output for agent publication.'
        }
    }
    $flagshipCatalog = @(Get-FlagshipAgentCatalog)
    $flagshipByKey = @{}
    foreach ($entry in $flagshipCatalog) {
        $flagshipByKey[$entry.id] = $entry.id
        $flagshipByKey[$entry.agent] = $entry.id
    }
    $expanded = [Collections.Generic.List[string]]::new()
    foreach ($name in $Agent) {
        if ($name -eq 'flagship') {
            if (-not $flagshipCatalog.Count) { throw 'No flagship agents found in workbench/agents.json.' }
            foreach ($entry in $flagshipCatalog) { $expanded.Add($entry.id) }
        } else {
            $expanded.Add($name)
        }
    }
    $flagshipVenvReady = $false
    foreach ($name in $expanded) {
        if ($name -notmatch '^[a-z0-9-]+$') { throw "No deployable agent named $name under hosted-agents." }
        $sample = Join-Path $PSScriptRoot "hosted-agents/$name"
        if (Test-Path -LiteralPath (Join-Path $sample 'deploy.py')) {
            $venv = Join-Path $sample '.venv'
            Invoke-Native $hostPython @('-m', 'venv', $venv)
            $python = Join-Path $venv $(if ($IsWindows) { 'Scripts/python.exe' } else { 'bin/python' })
            Invoke-Native $python @('-m', 'pip', 'install', '--quiet', '-r', (Join-Path $sample 'requirements-deploy.txt'))
            if (-not (Confirm-Apply "publishing $name (creates a billable version and changes routing)")) { throw "Publishing $name was not approved." }
            $env:FOUNDRY_PROJECT_ENDPOINT = $endpoint
            $env:FOUNDRY_MODEL_NAME = $model
            try { Invoke-Native $python @((Join-Path $sample 'deploy.py')) } finally {
                Remove-Item Env:FOUNDRY_PROJECT_ENDPOINT, Env:FOUNDRY_MODEL_NAME -ErrorAction SilentlyContinue
            }
            continue
        }
        if ($flagshipByKey.ContainsKey($name)) {
            $flagshipId = $flagshipByKey[$name]
            $publisherScript = Join-Path $PSScriptRoot 'hosted-agents/publish_flagship.py'
            $requirements = Join-Path $PSScriptRoot 'hosted-agents/basic-responses-agent/requirements-deploy.txt'
            $venv = Join-Path $PSScriptRoot 'hosted-agents/.venv-flagship'
            $python = Join-Path $venv $(if ($IsWindows) { 'Scripts/python.exe' } else { 'bin/python' })
            if (-not $flagshipVenvReady) {
                Invoke-Native $hostPython @('-m', 'venv', $venv)
                Invoke-Native $python @('-m', 'pip', 'install', '--quiet', '-r', $requirements)
                $flagshipVenvReady = $true
            }
            if (-not (Confirm-Apply "publishing flagship agent $flagshipId (creates a billable version and changes routing)")) { throw "Publishing $flagshipId was not approved." }
            $env:FOUNDRY_PROJECT_ENDPOINT = $endpoint
            $env:FOUNDRY_MODEL_NAME = $model
            try { Invoke-Native $python @($publisherScript, '--agent', $flagshipId) } finally {
                Remove-Item Env:FOUNDRY_PROJECT_ENDPOINT, Env:FOUNDRY_MODEL_NAME -ErrorAction SilentlyContinue
            }
            continue
        }
        throw "No deployable agent named $name under hosted-agents."
    }
}

# Dot-sourcing loads only the functions, so tests can call them.
if ($MyInvocation.InvocationName -eq '.') { return }
if (-not $Subscription) { throw '-Subscription is required.' }
if ($PSBoundParameters.ContainsKey('ModelCapacity') -or $PSBoundParameters.ContainsKey('ModelQuotaName')) {
    throw '-ModelCapacity and -ModelQuotaName no longer override deployment inputs. Set model_router_deployment or model_deployment in reviewed Terraform inputs (or use scripts/prepare-fresh-install.ps1).'
}

$selected = Get-StageOrder $Stage
if ($ApproveDelete -and @($selected).Count -ne 1) {
    throw '-ApproveDelete needs exactly one -Stage, because two stages can use the same resource address.'
}
Assert-StageSelection $selected
foreach ($name in $selected) {
    if ($script:PlanOnlyStopped) { break }
    if ($PlanOnly -and $name -in @('image', 'verify', 'agents')) {
        Write-Host "PlanOnly: stopped before $name. Builds, runtime checks and publication are not Terraform plans."
        break
    }
    Write-Host "`n== $name =="
    switch ($name) {
        'preflight' { Test-Preflight $selected }
        'bootstrap' { Invoke-BootstrapStage }
        'platform' { Invoke-PlatformStage }
        'runner' { Invoke-RunnerStage }
        'lab-foundation' { Invoke-LabFoundationStage }
        'image' { Invoke-ImageStage }
        'lab' { Invoke-LabStage }
        'identity' { Invoke-IdentityStage }
        'verify' { Invoke-VerifyStage }
        'agents' { Invoke-AgentsStage }
    }
}
