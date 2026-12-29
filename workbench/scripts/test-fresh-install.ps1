#Requires -Version 7.0
# Regression checks use synthetic files and command doubles only.
$ErrorActionPreference = 'Stop'
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$subscription = '11111111-2222-3333-4444-555555555555'
. (Join-Path $root 'deploy.ps1') -Subscription $subscription -StateContainer reviewed-state

function Assert-Equal($Expected, $Actual, [string]$Name) {
    if ($Expected -ne $Actual) { throw "$Name failed: expected '$Expected', got '$Actual'." }
}
function Assert-Rejected([scriptblock]$Action, [string]$Message) {
    try { & $Action } catch {
        if ($_.Exception.Message -notmatch $Message) { throw }
        return
    }
    throw "Expected rejection matching: $Message"
}
function Get-Native { throw 'External commands are forbidden in these tests.' }
function Invoke-Native { throw 'External commands are forbidden in these tests.' }

$temporary = Join-Path ([IO.Path]::GetTempPath()) ('fresh-install-test-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $temporary | Out-Null
try {
    $platformDir = Join-Path $temporary 'terraform'
    $labDir = Join-Path $temporary 'workbench/infra'
    $runnerDir = Join-Path $platformDir 'runner'
    foreach ($directory in @($platformDir, $labDir, $runnerDir, (Join-Path $platformDir 'bootstrap'), (Join-Path $platformDir 'identity'))) {
        New-Item -ItemType Directory -Path $directory -Force | Out-Null
    }
    Copy-Item (Join-Path $root 'deploy.ps1') (Join-Path $temporary 'deploy.ps1')
    $inputsPath = Join-Path $platformDir 'terraform.tfvars.json'
    $inputs = @{
        subscription_id = $subscription
        location = 'westus3'
        model_deployment = @{ format = 'OpenAI'; name = 'gpt-4.1-mini'; sku_name = 'GlobalStandard'; capacity = 3 }
        additional_model_deployments = @{
            second = @{ format = 'OpenAI'; name = 'gpt-4.1-mini'; sku_name = 'GlobalStandard'; capacity = 2 }
        }
        model_router_deployment = $null
    }
    Assert-Rejected { Get-ModelQuotaRequirements } 'capacity unresolved'
    ConvertTo-Json -InputObject @($inputs) -Depth 10 | Set-Content -LiteralPath $inputsPath
    Assert-Rejected { Get-ModelQuotaRequirements } 'must be a JSON object'
    $inputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
    $requirements = @(Get-ModelQuotaRequirements)
    Assert-Equal 1 $requirements.Count 'shared quotas are grouped'
    Assert-Equal 5 $requirements[0].Capacity 'all effective deployment capacities are included'
    Assert-Rejected { Assert-ModelQuota $requirements @() } 'expected one numeric quota'
    $quota = [pscustomobject]@{ name = @{ value = 'OpenAI.GlobalStandard.gpt-4.1-mini' }; limit = 10; currentValue = 6 }
    Assert-Rejected { Assert-ModelQuota $requirements @($quota) } 'has 4 units free'
    $quota.currentValue = 5
    Assert-ModelQuota $requirements @($quota)
    $quota.limit = $null
    Assert-Rejected { Assert-ModelQuota $requirements @($quota) } 'expected one numeric quota'
    $inputs.model_router_deployment = @{ capacity = 1 }
    $inputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
    Assert-Rejected { Get-ModelQuotaRequirements } 'Router capacity unresolved'
    $inputs.model_router_deployment = @{
        deployment_name = 'custom-router'
        sku_name = 'DataZoneStandard'
        capacity = 12
        routing_mode = 'cost'
        models = @(
            @{ format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14' }
        )
    }
    $inputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
    $explicitRequirements = @(Get-ModelQuotaRequirements)
    Assert-Equal 2 $explicitRequirements.Count 'explicit Router adds its own quota requirement alongside fixed models'
    Assert-Equal 'OpenAI.DataZoneStandard.ModelRouter' $explicitRequirements[0].Name 'explicit Router uses DataZoneStandard ModelRouter quota key'
    Assert-Equal 12 $explicitRequirements[0].Capacity 'explicit Router honors custom capacity'
    Assert-Equal 'OpenAI.GlobalStandard.gpt4.1mini' $explicitRequirements[1].Name 'fixed model quota remains checked alongside Router'
    Assert-Equal 5 $explicitRequirements[1].Capacity 'grouped fixed model capacity is preserved alongside Router'
    $fixedUsage = [pscustomobject]@{ name = @{ value = 'OpenAI.GlobalStandard.gpt-4.1-mini' }; limit = 10; currentValue = 5 }
    $routerUsage = [pscustomobject]@{ name = @{ value = 'OpenAI.DataZoneStandard.ModelRouter' }; limit = 20; currentValue = 9 }
    Assert-Rejected { Assert-ModelQuota $explicitRequirements @($fixedUsage, $routerUsage) } 'OpenAI\.DataZoneStandard\.ModelRouter has 11 units free'
    $routerUsage.currentValue = 8
    $explicitOutput = (Assert-ModelQuota $explicitRequirements @($fixedUsage, $routerUsage) 6>&1 | Out-String)
    if ($explicitOutput -notmatch 'model-router module') { throw 'Router quota message must note Terraform model-router apply-time verification.' }
    foreach ($badRouter in @(
            'model-router',
            @{ sku_name = 'Standard'; capacity = 10; models = @(@{ format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14' }) },
            @{ sku_name = 'GlobalStandard'; capacity = 0; models = @(@{ format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14' }) },
            @{ sku_name = 'GlobalStandard'; capacity = 2.5; models = @(@{ format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14' }) },
            @{ sku_name = 'GlobalStandard'; capacity = 10; models = @() })) {
        $inputs.model_router_deployment = $badRouter
        $inputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
        Assert-Rejected { Get-ModelQuotaRequirements } 'Router capacity unresolved'
    }
    foreach ($arrayRouter in @('[]', '[{"sku_name":"GlobalStandard","capacity":10,"models":[{"format":"OpenAI","name":"gpt-4.1-mini","version":"2025-04-14"}]}]')) {
        $rawJson = '{"subscription_id":"' + $subscription + '","location":"westus3","model_deployment":{"format":"OpenAI","name":"gpt-4.1-mini","sku_name":"GlobalStandard","capacity":3},"additional_model_deployments":{},"model_router_deployment":' + $arrayRouter + '}'
        Set-Content -LiteralPath $inputsPath -Value $rawJson
        Assert-Rejected { Get-ModelQuotaRequirements } 'Router capacity unresolved'
    }
    $inputs.Remove('model_router_deployment')
    $inputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
    Assert-Rejected { Get-ModelQuotaRequirements } 'Router capacity unresolved'
    $inputs.model_router_deployment = $null
    $inputs.model_deployment.capacity = 1.5
    $inputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
    Assert-Rejected { Get-ModelQuotaRequirements } 'positive whole capacity'
    $inputs.model_deployment.capacity = 3
    $inputs.location = 'westus'
    $inputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
    Assert-Rejected { Get-ModelQuotaRequirements } 'location must match'
    $inputs.location = 'westus3'
    $inputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
    $override = Join-Path $platformDir 'legacy.auto.tfvars'
    Set-Content -LiteralPath $override -Value 'model_router_deployment = null'
    Assert-Rejected { Get-ModelQuotaRequirements } 'capacity unresolved'
    Remove-Item -LiteralPath $override
    $previousOverride = $env:TF_VAR_readiness_test
    try {
        $env:TF_VAR_readiness_test = 'override'
        Assert-Rejected { Get-ModelQuotaRequirements } 'capacity unresolved'
    } finally { $env:TF_VAR_readiness_test = $previousOverride }
    Remove-Item -LiteralPath $inputsPath

    Assert-Rejected { Get-StateAccount } 'Select -StateAccount'
    $StateAccount = 'stexample'
    $hcl = New-BackendHcl 'stexample' 'ai-foundry/dev.tfstate'
    if ($hcl -notmatch 'container_name\s*=\s*"reviewed-state"') { throw 'The explicit backend container was dropped.' }
    $backend = Join-Path $platformDir 'backend.hcl'
    Set-Content -LiteralPath $backend -Value $hcl
    Assert-BackendConfig $backend 'ai-foundry/dev.tfstate'
    Assert-Rejected { Assert-BackendConfig $backend 'ai-foundry/runner-dev.tfstate' } 'differs from'
    Add-Content -LiteralPath $backend -Value 'access_key = "forbidden-test-value"'
    Assert-Rejected { Assert-BackendConfig $backend 'ai-foundry/dev.tfstate' } 'differs from'
    Remove-Item -LiteralPath $backend
    & {
        $containerId = "/subscriptions/$subscription/resourceGroups/$StateResourceGroup/providers/Microsoft.Storage/storageAccounts/stexample/blobServices/default/containers/reviewed-state"
        $script:backendAnonymousAccess = 'None'
        $script:backendArmReads = 0
        function Get-Native([string]$Command, [string[]]$Arguments) {
            $script:backendArmReads++
            if (($Arguments[0..2] -join ',') -eq 'storage,account,show') {
                if ($Arguments -notcontains 'stexample') { throw 'Backend account was not explicit.' }
                return '{"name":"stexample","publicNetworkAccess":"Disabled","allowSharedKeyAccess":false}'
            }
            Assert-Equal 'rest,--method,GET,--url' ($Arguments[0..3] -join ',') 'container lookup is ARM GET only'
            Assert-Equal "https://management.azure.com/${containerId}?api-version=2025-01-01" $Arguments[4] 'container lookup targets the explicit account/container, not state blobs'
            @{ id = $containerId; properties = @{ publicAccess = $script:backendAnonymousAccess } } | ConvertTo-Json
        }
        Assert-Equal 'stexample' (Get-StateAccount) 'explicit private account and container are accepted'
        Assert-Equal 2 $script:backendArmReads 'no storage list, key or state requests occur'
        $script:backendAnonymousAccess = 'Blob'
        Assert-Rejected { Get-StateAccount } 'disallow anonymous access'
    }
    Assert-Rejected { Initialize-Backend $platformDir 'ai-foundry/dev.tfstate' } 'Confirm ownership'
    $ApproveBackendInitialization = [switch]$true
    $syntheticStatePath = Join-Path $platformDir 'terraform.tfstate'
    Set-Content -LiteralPath $syntheticStatePath -Value 'Synthetic sentinel; never read or migrate.'
    Assert-Rejected { Initialize-Backend $platformDir 'ai-foundry/dev.tfstate' } 'Automatic migration is forbidden'
    Assert-Equal 'Synthetic sentinel; never read or migrate.' (Get-Content -LiteralPath $syntheticStatePath) 'state sentinel is untouched'
    Remove-Item -LiteralPath $syntheticStatePath
    Assert-Rejected { Test-LabAppExists } 'External commands are forbidden'
    & {
        $script:labSnapshot = '{"format_version":"1.0"}'
        $script:labSnapshotFailed = $false
        function Get-Native([string]$Command, [string[]]$Arguments) {
            Assert-Equal 'show,-json' (($Arguments | Select-Object -Skip 1) -join ',') 'foundation uses the structured snapshot, not state list'
            if ($script:labSnapshotFailed) { throw 'Synthetic backend read failure' }
            $script:labSnapshot
        }
        function Initialize-LabRoot { }
        function Invoke-ReviewedApply([string]$Directory, [string]$Label, [string[]]$PlanArguments = @()) {
            $script:foundationArguments = $PlanArguments -join ','
        }
        foreach ($fixture in @(
                @{ Json = '{"format_version":"1.0"}'; Exists = $false },
                @{ Json = '{"format_version":"1.0","values":{"root_module":{}}}'; Exists = $false },
                @{ Json = '{"format_version":"1.0","values":{"root_module":{"resources":[{"address":"azurerm_container_registry.this","mode":"managed","type":"azurerm_container_registry","name":"this"}]}}}'; Exists = $false },
                @{ Json = '{"format_version":"1.0","values":{"root_module":{"resources":[{"address":"azurerm_container_app.this[0]","mode":"managed","type":"azurerm_container_app","name":"this"}]}}}'; Exists = $true },
                @{ Json = '{"format_version":"1.0","values":{"root_module":{"child_modules":[{"address":"module.existing","resources":[{"address":"module.existing.azurerm_container_app.other","mode":"managed","type":"azurerm_container_app","name":"other"}]}]}}}'; Exists = $true })) {
            $script:labSnapshot = $fixture.Json
            Assert-Equal $fixture.Exists (Test-LabAppExists) 'foundation distinguishes empty, partial and existing-app snapshots'
        }
        $script:labSnapshot = '{"format_version":"1.0"}'
        $script:foundationArguments = $null
        Invoke-LabFoundationStage
        Assert-Equal '-var-file=dev.tfvars,-var=bootstrap_only=true' $script:foundationArguments 'a confirmed absent snapshot can reach the fresh foundation plan'
        $script:labSnapshotFailed = $true
        $script:foundationArguments = $null
        Assert-Rejected { Invoke-LabFoundationStage } 'Synthetic backend read failure'
        Assert-Equal $null $script:foundationArguments 'backend errors never reach a foundation plan'
        $script:labSnapshotFailed = $false
        foreach ($invalid in @(
                '{invalid', '{}', '[]', '[{"format_version":"1.0"}]',
                '{"format_version":1.0}',
                '{"format_version":"1.0","error":"read failed"}',
                '{"format_version":"1.0","values":null}',
                '{"format_version":"1.0","values":{}}',
                '{"format_version":"1.0","values":{"root_module":{"resources":{}}}}',
                '{"format_version":"1.0","values":{"root_module":{"resources":[null]}}}',
                '{"format_version":"1.0","values":{"root_module":{"resources":[{"address":"unrelated","mode":"managed","type":"azurerm_container_app","name":"this"}]}}}',
                '{"format_version":"1.0","values":{"root_module":{"child_modules":[{}]}}}')) {
            $script:labSnapshot = $invalid
            Assert-Rejected { Invoke-LabFoundationStage } 'JSON|Lab state'
            Assert-Equal $null $script:foundationArguments 'unknown or malformed snapshots never reach a foundation plan'
        }
    }

    Assert-Rejected { Assert-RunnerInputs } 'existing reviewed NAT'
    $ApproveSharedEgress = [switch]$true; $RunnerNatGatewayName = 'reviewed-existing-nat'
    Assert-Rejected { Assert-RunnerInputs } 'RegistryPrivateEndpointIps'
    $RegistryPrivateEndpointIps = @('10.42.0.4', '10.42.0.5')
    $FoundryPrivateEndpointIps = @('10.42.0.6')
    $StateBackendPrivateEndpointIps = @('203.0.113.1')
    Assert-Rejected { Assert-RunnerInputs } 'RFC1918'
    $StateBackendPrivateEndpointIps = @('10.44.0.4')
    Assert-RunnerInputs
    $runnerInputs = Join-Path $runnerDir 'dev.tfvars'
    Set-Content -LiteralPath $runnerInputs -Value @'
nat_gateway_name = "reviewed-existing-nat"
registry_private_endpoint_ips = ["10.42.0.4", "10.42.0.5"]
foundry_private_endpoint_ips = ["10.42.0.6"]
state_backend_private_endpoint_ips = ["10.44.0.4"]
'@
    Assert-RunnerInputs
    $FoundryPrivateEndpointIps = @('10.42.0.7')
    Assert-Rejected { Assert-RunnerInputs } 'differs from'
    Remove-Item -LiteralPath $runnerInputs

    & {
        . (Join-Path $root 'scripts/prepare-fresh-install.ps1') -Subscription $subscription -StateAccount stexample `
            -StateContainer reviewed-state -StateResourceGroup rg-state `
            -BlobPrivateDnsZoneId "/subscriptions/$subscription/resourceGroups/rg-state/providers/Microsoft.Network/privateDnsZones/privatelink.blob.core.windows.net" `
            -MonthlyBudget 17 -BudgetRecipient test@example.invalid -BudgetStartDate '2026-12-01T00:00:00Z' `
            -BaseName custom -Environment test -ModelCapacity 4
        Assert-Rejected { New-FreshInstallInputs $temporary } 'Confirm a new installation'
        $ConfirmNewInstallation = [switch]$true
        Assert-Rejected { New-FreshInstallInputs $temporary } 'Pass -DeploymentPrincipalId'
        $DeploymentPrincipalId = '00000000-0000-0000-0000-000000000000'
        Assert-Rejected { New-FreshInstallInputs $temporary } '-DeploymentPrincipalId is the all-zero placeholder'
        $DeploymentPrincipalId = '55555555-5555-5555-5555-55555555555A'
        Assert-Rejected { New-FreshInstallInputs $temporary } 'Microsoft Entra sign-in'
        $EntraTenantId = '33333333-3333-3333-3333-333333333333'
        $NoSignIn = [switch]$true
        Assert-Rejected { New-FreshInstallInputs $temporary } 'either -NoSignIn or'
        $NoSignIn = [switch]$false
        Assert-Rejected { New-FreshInstallInputs $temporary } 'Microsoft Entra sign-in'
        $EntraClientId = '44444444-4444-4444-4444-444444444444'
        foreach ($zeroName in 'EntraTenantId', 'EntraClientId') {
            $realId = Get-Variable -Name $zeroName -ValueOnly
            Set-Variable -Name $zeroName -Value '00000000-0000-0000-0000-000000000000'
            Assert-Rejected { New-FreshInstallInputs $temporary } "-$zeroName is the all-zero placeholder"
            Set-Variable -Name $zeroName -Value $realId
        }
        Assert-Equal $false (Test-Path -LiteralPath (Join-Path $temporary 'workbench/infra/dev.tfvars.json')) 'missing sign-in inputs stop preparation before anything is written'
        $bootstrapInputs = Join-Path $temporary 'terraform/bootstrap/dev.tfvars'
        Set-Content -LiteralPath $bootstrapInputs -Value '# Synthetic retained bootstrap input'
        Assert-Rejected { New-FreshInstallInputs $temporary } 'Existing installation artifacts'
        Assert-Equal '# Synthetic retained bootstrap input' (Get-Content -LiteralPath $bootstrapInputs) 'bootstrap artifacts must be retained, not bypassed by profile preparation'
        Assert-Equal $false (Test-Path -LiteralPath (Join-Path $temporary 'terraform/terraform.tfvars.json')) 'bootstrap artifacts stop preparation before any platform input is written'
        Assert-StageSelection @('bootstrap')
        Remove-Item -LiteralPath $bootstrapInputs
        Copy-Item (Join-Path $root 'terraform/variables.tf') (Join-Path $platformDir 'variables.tf')
        New-FreshInstallInputs $temporary
        function Invoke-ForbiddenPreparedStage { $script:preparedStageCommand = $true; throw 'Unexpected stage command' }
        function az { Invoke-ForbiddenPreparedStage }
        Assert-StageSelection @($Stage)
        foreach ($case in @(
                @{ Name = 'explicit bootstrap'; Stages = @('bootstrap') },
                @{ Name = 'mixed stages'; Stages = @('preflight', 'bootstrap') })) {
            $dispatchArguments = @{
                Subscription = $subscription
                StateAccount = 'stexample'
                StateContainer = 'reviewed-state'
                TerraformCommand = 'Invoke-ForbiddenPreparedStage'
            }
            if ($case.Stages.Count) { $dispatchArguments.Stage = $case.Stages }
            $script:preparedStageCommand = $false
            Assert-Rejected { & (Join-Path $temporary 'deploy.ps1') @dispatchArguments } 'Prepared JSON.*bootstrap stage'
            Assert-Equal $false $script:preparedStageCommand "$($case.Name) rejects before any stage command"
            Assert-Equal $false (Test-Path -LiteralPath $bootstrapInputs) "$($case.Name) cannot create bootstrap inputs"
        }
        Assert-StageSelection @('platform', 'lab-foundation')
        $platform = Get-Content -LiteralPath (Join-Path $temporary 'terraform/terraform.tfvars.json') -Raw | ConvertFrom-Json
        $lab = Get-Content -LiteralPath (Join-Path $temporary 'workbench/infra/dev.tfvars.json') -Raw | ConvertFrom-Json
        Assert-Equal 'westus3' $platform.location 'fresh profile defaults to single-region westus3'
        Assert-Equal 'basic' $platform.ai_search_sku 'fresh profile uses Basic Search'
        Assert-Equal 1 $platform.log_analytics_daily_quota_gb 'fresh profile caps Log Analytics ingestion'
        foreach ($nsgOption in 'enable_jumpbox_subnet_nsg', 'enable_private_endpoints_subnet_nsg', 'enable_agent_services_subnet_nsg') {
            Assert-Equal $true $platform.$nsgOption "fresh profile turns on $nsgOption"
        }
        Assert-Equal $false ($platform.PSObject.Properties.Name -contains 'enable_platform_alerts') 'fresh profile leaves alerts off because they need an owner email'
        Assert-Equal $null $platform.model_deployment 'fresh profile deploys Model Router only without a fixed fallback model'
        Assert-Equal $false ($platform.PSObject.Properties.Name -contains 'model_router_deployment') 'fresh profile inherits the default Model Router subset'
        Assert-Equal '55555555-5555-5555-5555-55555555555a' $platform.deployment_principal_id 'fresh profile pins the deployer that gets Foundry User'
        Assert-Equal $true ($lab.PSObject.Properties.Name -contains 'agent_creation_model') 'fresh profile declares agent_creation_model'
        Assert-Equal $null $lab.agent_creation_model 'fresh profile leaves agent_creation_model null so Lab inherits model-router from platform_state'
        Assert-Equal 17 $lab.lab_budget.amount 'only the operator supplies the budget'
        Assert-Equal $true $lab.entra_auth_enabled 'fresh profile turns on Entra sign-in'
        Assert-Equal '33333333-3333-3333-3333-333333333333' $lab.entra_auth_tenant_id 'sign-in tenant reaches Terraform'
        Assert-Equal '44444444-4444-4444-4444-444444444444' $lab.entra_auth_client_id 'sign-in app registration reaches Terraform'
        Assert-Equal 'test@example.invalid' $lab.lab_budget.contact_emails[0] 'operator recipient reaches Terraform'
        Assert-Equal 'reviewed-state' $lab.platform_state.container_name 'explicit state container reaches Lab inputs'
        Assert-Equal 'ai-foundry/test.tfstate' $lab.platform_state.key 'state keys are environment-specific'
        Assert-Equal (Get-RegistryName $subscription custom test) $lab.registry_name 'profile naming preserves the selected environment'
        function Get-StateAccount { 'stexample' }
        function Initialize-Backend { }
        function Initialize-PlatformRoot { $script:freshPlatformInitialized = $true }
        function Invoke-ReviewedApply([string]$Directory, [string]$Label, [string[]]$PlanArguments = @()) {
            $script:freshPlan = @{ Label = $Label; Arguments = $PlanArguments }
        }
        Invoke-PlatformStage
        Assert-Equal 'platform' $script:freshPlan.Label 'platform consumes prepared JSON without an HCL overlay'
        Assert-Equal $false (Test-Path -LiteralPath (Join-Path $platformDir 'terraform.tfvars')) 'platform never generates a conflicting overlay'
        foreach ($name in 'TF_VAR_model_deployment', 'TF_CLI_ARGS_plan') {
            $envPath = "Env:$name"
            $previousOverride = Get-Item -LiteralPath $envPath -ErrorAction SilentlyContinue
            Set-Item -LiteralPath $envPath -Value 'unreviewed-override'
            $script:freshPlatformInitialized = $false; $script:freshPlan = $null
            try {
                Assert-Rejected { Invoke-PlatformStage } 'capacity unresolved'
            } finally {
                if ($null -eq $previousOverride) {
                    Remove-Item -LiteralPath $envPath
                } else {
                    Set-Item -LiteralPath $envPath -Value $previousOverride.Value
                }
            }
            Assert-Equal $false $script:freshPlatformInitialized "$name stops a staged platform run before initialization"
            Assert-Equal $null $script:freshPlan "$name cannot reach platform planning"
        }
        foreach ($name in 'terraform.tfvars', 'late.auto.tfvars', '.late.auto.tfvars.json') {
            $lateOverride = Join-Path $platformDir $name
            Set-Content -LiteralPath $lateOverride -Value 'Unreviewed platform inputs'
            $script:freshPlatformInitialized = $false; $script:freshPlan = $null
            try { Assert-Rejected { Invoke-PlatformStage } 'capacity unresolved' } finally { Remove-Item -LiteralPath $lateOverride -Force }
            Assert-Equal $false $script:freshPlatformInitialized "$name stops before initialization"
            Assert-Equal $null $script:freshPlan "$name cannot reach platform planning"
        }
        $savedPlatform = Get-Content -LiteralPath $inputsPath -Raw
        $freshQuota = @(Get-ModelQuotaRequirements)
        Assert-Equal 1 $freshQuota.Count 'router-only fresh install resolves only default Model Router quota'
        Assert-Equal 'OpenAI.GlobalStandard.ModelRouter' $freshQuota[0].Name 'router-only fresh install includes OpenAI.GlobalStandard.ModelRouter quota'
        Assert-Equal 250 $freshQuota[0].Capacity 'router-only fresh install inherits Terraform default Model Router capacity'
        $triageInputs = Get-Content -LiteralPath $inputsPath -Raw | ConvertFrom-Json -AsHashtable
        try {
            $triageInputs['model_router_triage_deployment'] = $null
            $triageInputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
            $nullTriageQuota = @(Get-ModelQuotaRequirements)
            Assert-Equal 1 $nullTriageQuota.Count 'explicit null triage router adds no extra quota'
            Assert-Equal 250 $nullTriageQuota[0].Capacity 'explicit null triage router keeps default capacity'

            $triageInputs['model_router_triage_deployment'] = @{ sku_name = 'GlobalStandard'; capacity = 10; routing_mode = 'cost' }
            $triageInputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
            $combinedTriageQuota = @(Get-ModelQuotaRequirements)
            Assert-Equal 1 $combinedTriageQuota.Count 'same-SKU triage router combines with primary Model Router quota'
            Assert-Equal 'OpenAI.GlobalStandard.ModelRouter' $combinedTriageQuota[0].Name 'combined triage quota keeps GlobalStandard ModelRouter key'
            Assert-Equal 260 $combinedTriageQuota[0].Capacity 'same-SKU triage router adds its capacity to primary Model Router quota'

            $triageInputs['model_router_triage_deployment'] = @{ sku_name = 'DataZoneStandard'; capacity = 5; routing_mode = 'cost' }
            $triageInputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
            $splitTriageQuota = @(Get-ModelQuotaRequirements)
            Assert-Equal 2 $splitTriageQuota.Count 'different-SKU triage router adds a separate ModelRouter quota requirement'
            Assert-Equal 'OpenAI.DataZoneStandard.ModelRouter' $splitTriageQuota[0].Name 'split triage quota tracks DataZoneStandard ModelRouter'
            Assert-Equal 5 $splitTriageQuota[0].Capacity 'split triage quota preserves DataZoneStandard capacity'
            Assert-Equal 'OpenAI.GlobalStandard.ModelRouter' $splitTriageQuota[1].Name 'split triage quota preserves GlobalStandard primary ModelRouter'
            Assert-Equal 250 $splitTriageQuota[1].Capacity 'split triage quota preserves GlobalStandard primary capacity'

            foreach ($badTriage in @(
                    @{},
                    @{ sku_name = 'GlobalStandard'; capacity = 10; models = @() },
                    @{ deployment_name = 'MODEL-ROUTER'; sku_name = 'GlobalStandard'; capacity = 10 }
                )) {
                $triageInputs['model_router_triage_deployment'] = $badTriage
                $triageInputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
                Assert-Rejected { Get-ModelQuotaRequirements } 'Router capacity unresolved'
            }

            $triageInputs['model_router_deployment'] = $null
            $triageInputs['model_router_triage_deployment'] = @{ sku_name = 'GlobalStandard'; capacity = 10 }
            $triageInputs | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
            Assert-Rejected { Get-ModelQuotaRequirements } 'configure model_router_deployment, model_deployment, or additional_model_deployments'
        } finally { Set-Content -LiteralPath $inputsPath -Value $savedPlatform -NoNewline }
        $freshRouterUsage = [pscustomobject]@{ name = @{ value = 'OpenAI.GlobalStandard.ModelRouter' }; limit = 300; currentValue = 51 }
        Assert-Rejected { Assert-ModelQuota $freshQuota @() } 'expected one numeric quota entry for OpenAI\.GlobalStandard\.ModelRouter'
        Assert-Rejected { Assert-ModelQuota $freshQuota @($freshRouterUsage) } 'OpenAI\.GlobalStandard\.ModelRouter has 249 units free'
        $freshRouterUsage.currentValue = 50
        $freshQuotaOutput = (Assert-ModelQuota $freshQuota @($freshRouterUsage) 6>&1 | Out-String)
        if ($freshQuotaOutput -notmatch 'OpenAI\.GlobalStandard\.ModelRouter: 250 units free; configured capacity 250\.') {
            throw "Router-first Assert-ModelQuota did not report ModelRouter quota: $freshQuotaOutput"
        }
        if ($freshQuotaOutput -notmatch 'model-router module') {
            throw "Router-first Assert-ModelQuota did not note Terraform model-router verification: $freshQuotaOutput"
        }
        $variablesBackup = Join-Path $temporary 'variables.tf.bak'
        Move-Item -LiteralPath (Join-Path $platformDir 'variables.tf') -Destination $variablesBackup
        try {
            Assert-Rejected { Get-ModelQuotaRequirements } 'Router capacity unresolved'
        } finally { Move-Item -LiteralPath $variablesBackup -Destination (Join-Path $platformDir 'variables.tf') }
        $tfOverride = Join-Path $platformDir 'override.tf'
        Set-Content -LiteralPath $tfOverride -Value 'variable "model_router_deployment" { default = null }'
        try {
            Assert-Rejected { Get-ModelQuotaRequirements } 'Router capacity unresolved'
        } finally { Remove-Item -LiteralPath $tfOverride -Force }
        $platform | Add-Member -NotePropertyName model_router_deployment -NotePropertyValue @{ capacity = 1 } -Force
        $script:freshPlan = $null
        try {
            $platform | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $inputsPath
            Assert-Rejected { Get-ModelQuotaRequirements } 'Router capacity unresolved'
            Invoke-PlatformStage
            Assert-Equal 'platform' $script:freshPlan.Label 'precedence checks do not impose preflight quota policy on explicitly reviewed plans'
        } finally { Set-Content -LiteralPath $inputsPath -Value $savedPlatform -NoNewline }
        function Test-LabAppExists { $false }
        Invoke-LabFoundationStage
        Assert-Equal '-var-file=dev.tfvars.json,-var=bootstrap_only=true' ($script:freshPlan.Arguments -join ',') 'foundation plans use the prepared JSON inputs'
        function Test-LabAppExists { $true }
        $script:freshPlan = $null
        Invoke-LabFoundationStage
        Assert-Equal $null $script:freshPlan 'foundation cannot re-bootstrap an existing app'
        $saved = Get-Content -LiteralPath (Join-Path $temporary 'terraform/terraform.tfvars.json') -Raw
        Assert-Rejected { New-FreshInstallInputs $temporary } 'Existing installation artifacts'
        Assert-Equal $saved (Get-Content -LiteralPath (Join-Path $temporary 'terraform/terraform.tfvars.json') -Raw) 'fresh preparation never rewrites an existing installation'
    }

    $fixedTemporary = Join-Path ([IO.Path]::GetTempPath()) ('fresh-install-fixed-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $fixedTemporary | Out-Null
    try {
        $fixedPlatformDir = Join-Path $fixedTemporary 'terraform'
        $fixedLabDir = Join-Path $fixedTemporary 'workbench/infra'
        foreach ($directory in @($fixedPlatformDir, $fixedLabDir, (Join-Path $fixedPlatformDir 'bootstrap'), (Join-Path $fixedPlatformDir 'runner'), (Join-Path $fixedPlatformDir 'identity'))) {
            New-Item -ItemType Directory -Path $directory -Force | Out-Null
        }
        Copy-Item (Join-Path $root 'deploy.ps1') (Join-Path $fixedTemporary 'deploy.ps1')
        Copy-Item (Join-Path $root 'terraform/variables.tf') (Join-Path $fixedPlatformDir 'variables.tf')
        & {
            . (Join-Path $root 'scripts/prepare-fresh-install.ps1') -Subscription $subscription -StateAccount stexample `
                -StateContainer reviewed-state -StateResourceGroup rg-state `
                -BlobPrivateDnsZoneId "/subscriptions/$subscription/resourceGroups/rg-state/providers/Microsoft.Network/privateDnsZones/privatelink.blob.core.windows.net" `
                -MonthlyBudget 17 -BudgetRecipient test@example.invalid -BudgetStartDate '2026-12-01T00:00:00Z' `
                -BaseName custom -Environment test -ModelCapacity 4 -DisableModelRouter -ConfirmNewInstallation `
                -DeploymentPrincipalId 11111111-2222-3333-4444-555555555555 -NoSignIn
            New-FreshInstallInputs $fixedTemporary
            $fixedPlatform = Get-Content -LiteralPath (Join-Path $fixedPlatformDir 'terraform.tfvars.json') -Raw | ConvertFrom-Json
            $fixedLab = Get-Content -LiteralPath (Join-Path $fixedLabDir 'dev.tfvars.json') -Raw | ConvertFrom-Json
            Assert-Equal '11111111-2222-3333-4444-555555555555' $fixedPlatform.deployment_principal_id '-DeploymentPrincipalId pins the operator as deployer'
            Assert-Equal $true ($fixedPlatform.PSObject.Properties.Name -contains 'model_router_deployment') '-DisableModelRouter writes model_router_deployment explicitly'
            Assert-Equal $null $fixedPlatform.model_router_deployment '-DisableModelRouter disables Router explicitly'
            Assert-Equal 'gpt-4.1-mini' $fixedPlatform.model_deployment.name '-DisableModelRouter keeps fixed gpt-4.1-mini deployment'
            Assert-Equal 4 $fixedPlatform.model_deployment.capacity '-DisableModelRouter preserves operator model capacity'
            Assert-Equal 'gpt-4.1-mini' $fixedLab.agent_creation_model '-DisableModelRouter pins Lab to gpt-4.1-mini'
            Assert-Equal $false $fixedLab.entra_auth_enabled '-NoSignIn writes sign-in off explicitly'
            Assert-Equal $false ($fixedLab.PSObject.Properties.Name -contains 'entra_auth_client_id') '-NoSignIn writes no app registration'
            Assert-Rejected { New-FreshInstallInputs $fixedTemporary } 'Existing installation artifacts'
        }
        $platformDir = $fixedPlatformDir
        $fixedQuota = @(Get-ModelQuotaRequirements)
        Assert-Equal 1 $fixedQuota.Count '-DisableModelRouter resolves fixed-model quota cleanly'
        Assert-Equal 'OpenAI.GlobalStandard.gpt4.1mini' $fixedQuota[0].Name '-DisableModelRouter checks only gpt-4.1-mini quota'
        Assert-Equal 4 $fixedQuota[0].Capacity '-DisableModelRouter fixed quota matches operator capacity'
        $fixedOnlyUsage = @([pscustomobject]@{ name = @{ value = 'OpenAI.GlobalStandard.gpt-4.1-mini' }; limit = 10; currentValue = 6 })
        Assert-ModelQuota $fixedQuota $fixedOnlyUsage
    } finally {
        Remove-Item -LiteralPath $fixedTemporary -Recurse -Force
    }
} finally {
    Remove-Item -LiteralPath $temporary -Recurse -Force
}
Write-Host 'Fresh installation regression checks passed without Azure or Terraform.'
