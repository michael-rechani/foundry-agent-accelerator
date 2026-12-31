#Requires -Version 7.0
# Checks deploy.ps1's helpers and stage ordering. It never contacts Azure or runs Terraform.
$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot '../../deploy.ps1'
$subscription = '11111111-2222-3333-4444-555555555555'
. $script -Subscription $subscription -StateAccount stexample -StateContainer tfstate

function Assert-Equal($Expected, $Actual, [string]$Name) {
    if ($Expected -ne $Actual) { throw "$Name failed: expected '$Expected', got '$Actual'." }
}

$parse = $null
[void][Management.Automation.Language.Parser]::ParseFile((Resolve-Path $script), [ref]$null, [ref]$parse)
Assert-Equal 0 $parse.Count 'deploy.ps1 parses without errors'
try { & { . $script -Subscription $subscription -AgentModel 'invalid model' }; throw 'invalid agent model accepted' } catch {
    if ($_.Exception.Message -notmatch 'AgentModel') { throw }
}

Assert-Equal 'preflight,platform,verify' ((Get-StageOrder @('verify', 'platform', 'preflight')) -join ',') 'stages run in the fixed order'
Assert-Equal 'platform,runner,lab,identity,verify' ((Get-StageOrder @('identity', 'verify', 'lab', 'runner', 'platform')) -join ',') 'runner follows platform and identity follows lab'
Assert-Equal 'agents' ((Get-StageOrder @('agents')) -join ',') 'agents can run alone'
Assert-Equal '' ((Get-StageOrder @()) -join ',') 'no stages selected'

foreach ($address in '10.1.2.3', '172.16.0.1', '172.31.255.1', '192.168.1.1') { Assert-Equal $true (Test-PrivateAddress $address) "$address is private" }
foreach ($address in '8.8.8.8', '172.32.0.1', '100.64.0.1', '20.1.2.3', '::1') { Assert-Equal $false (Test-PrivateAddress $address) "$address is not private" }

$registry = Get-RegistryName $subscription 'aifnd'
Assert-Equal $registry (Get-RegistryName $subscription.ToUpperInvariant() 'aifnd') 'registry name ignores subscription case'
if ($registry -notmatch '^[a-z0-9]{5,50}$') { throw "Registry name '$registry' breaks the Lab's naming rule." }
if ($registry -eq (Get-RegistryName '99999999-2222-3333-4444-555555555555' 'aifnd')) { throw 'Registry names must differ across subscriptions.' }
Assert-Equal 'acraifnd666ff6cc' $registry 'the dev registry name is unchanged, so an adopted dev registry keeps it'
Assert-Equal $registry (Get-RegistryName $subscription 'aifnd' 'dev') 'naming dev explicitly gives the same name'
$testRegistry = Get-RegistryName $subscription 'aifnd' 'test'
if ($testRegistry -eq $registry) { throw 'Dev and test must not generate the same registry name.' }
if ($testRegistry -notmatch '^[a-z0-9]{5,50}$') { throw "Registry name '$testRegistry' breaks the Lab's naming rule." }
Assert-Equal $testRegistry (Get-RegistryName $subscription.ToUpperInvariant() 'aifnd' 'test') 'a non-dev registry name is stable'
if ($testRegistry -eq (Get-RegistryName $subscription 'aifnd' 'stage')) { throw 'Two non-dev environments must not share a registry name.' }

$digest = 'sha256:' + ('a' * 64)
Assert-Equal $digest (Get-ImageDigest @('building', "reg.azurecr.io/workbench@$digest", 'PRIVATE_BUILD_PUSH_AND_PULL_VERIFIED=True')) 'digest is read from the build output'
try { Get-ImageDigest @('no digest here'); throw 'missing digest accepted' } catch { if ($_.Exception.Message -notmatch 'did not report') { throw } }

$routerOutputs = '{"model_router_deployment_name":{"value":"custom-router"},"model_deployment_name":{"value":"gpt-4.1"},"private_output":{"value":"private-sensitive-value","sensitive":true}}'
$fixedOutputs = '{"model_deployment_name":{"value":"gpt-4.1"}}'
$nullRouterOutputs = '{"model_router_deployment_name":{"value":null},"model_deployment_name":{"value":"gpt-4.1"}}'
$selectedModel = Get-AgentModelFromOutputs $routerOutputs
Assert-Equal 'custom-router' $selectedModel.Name 'Router output is the default agent model'
Assert-Equal 'router' $selectedModel.Source 'Router selection identifies its source'
if (($selectedModel | ConvertTo-Json -Compress) -match 'private-sensitive-value') { throw 'Unrelated Terraform output was exposed.' }
foreach ($outputs in $fixedOutputs, $nullRouterOutputs) {
    $selectedModel = Get-AgentModelFromOutputs $outputs
    Assert-Equal 'gpt-4.1' $selectedModel.Name 'missing or null Router falls back to the fixed model'
    Assert-Equal 'fixed' $selectedModel.Source 'fixed-model fallback identifies its source'
}
foreach ($bad in @(
        @{ Json = '{invalid'; Error = 'valid JSON' },
        @{ Json = '[]'; Error = 'JSON object' },
        @{ Json = '{"model_router_deployment_name":{},"model_deployment_name":{"value":"gpt-4.1"}}'; Error = 'must contain a value' },
        @{ Json = '{"model_router_deployment_name":{"value":"invalid model"},"model_deployment_name":{"value":"gpt-4.1"}}'; Error = 'valid model deployment name' },
        @{ Json = '{"model_router_deployment_name":{"value":""},"model_deployment_name":{"value":"gpt-4.1"}}'; Error = 'valid model deployment name' },
        @{ Json = '{"model_deployment_name":{"value":null}}'; Error = 'valid model deployment name' },
        @{ Json = '{}'; Error = 'no primary model deployment output' })) {
    try { Get-AgentModelFromOutputs $bad.Json; throw 'invalid platform outputs were accepted' } catch {
        if ($_.Exception.Message -notmatch $bad.Error) { throw }
    }
}

$hcl = New-BackendHcl 'stexample' 'ai-foundry/dev.tfstate'
foreach ($expected in 'storage_account_name = "stexample"', 'key                  = "ai-foundry/dev.tfstate"', 'use_azuread_auth     = true', "subscription_id      = ""$subscription""") {
    if ($hcl -notmatch [regex]::Escape($expected)) { throw "Backend config lacks: $expected" }
}

$stateObject = New-StateObject 'stexample' 'ai-foundry/runner-dev.tfstate'
foreach ($expected in 'storage_account_name = "stexample"', 'key                  = "ai-foundry/runner-dev.tfstate"', "subscription_id      = ""$subscription""") {
    if ($stateObject -notmatch [regex]::Escape($expected)) { throw "State object lacks: $expected" }
}

$defaultStages = @($Stage)
foreach ($optIn in 'bootstrap', 'runner', 'identity', 'agents') {
    if ($defaultStages -contains $optIn) { throw "$optIn must be opt-in, not a default stage." }
}
Assert-Equal 'preflight,platform,lab-foundation,image,lab,verify' ((Get-StageOrder $defaultStages) -join ',') 'the default stages run in the documented order, without bootstrap'
Assert-Equal 'preflight,bootstrap,platform' ((Get-StageOrder @('platform', 'bootstrap', 'preflight')) -join ',') 'bootstrap stays available when selected explicitly'

# The removed model parameters must fail with a clear message before any stage runs.
foreach ($removed in @(@{ ModelCapacity = 4 }, @{ ModelQuotaName = 'OpenAI.GlobalStandard.ModelRouter' })) {
    try { & $script -Subscription $subscription @removed; throw "$($removed.Keys) was accepted" } catch {
        if ($_.Exception.Message -notmatch 'no longer override deployment inputs') { throw }
    }
}
foreach ($name in 'ModelCapacity', 'ModelQuotaName') {
    if (-not (Get-Command $script).Parameters[$name].Attributes.Where({ $_ -is [Parameter] -and $_.DontShow })) {
        throw "-$name must stay hidden: it only exists to explain that it was removed."
    }
}

$temporary = Join-Path ([IO.Path]::GetTempPath()) ('deploy-test-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $temporary | Out-Null
try {
    # The stub keeps test-private.ps1's real parameter block, so a renamed or retyped parameter fails here.
    $checkAst = [Management.Automation.Language.Parser]::ParseFile((Resolve-Path (Join-Path $PSScriptRoot 'test-private.ps1')), [ref]$null, [ref]$null)
    $stub = Join-Path $temporary 'stub-check.ps1'
    Set-Content -LiteralPath $stub -Value ($checkAst.ParamBlock.Extent.Text + "`n[pscustomobject]@{ BaseUrl = `$BaseUrl; PythonCommand = `$PythonCommand; SkipAgentCall = [bool]`$SkipAgentCall; SignedOut = [bool]`$SignedOut } | ConvertTo-Json -Compress")

    $bound = Invoke-PrivateCheck $stub 'https://lab.internal' $true | ConvertFrom-Json
    Assert-Equal 'https://lab.internal' $bound.BaseUrl 'verify passes the URL as BaseUrl'
    Assert-Equal 'python' $bound.PythonCommand 'verify leaves PythonCommand at its default'
    Assert-Equal $true $bound.SkipAgentCall 'verify skips the billable call by default'
    $bound = Invoke-PrivateCheck $stub 'https://lab.internal' $false | ConvertFrom-Json
    Assert-Equal 'https://lab.internal' $bound.BaseUrl 'verify passes the URL as BaseUrl with the agent call'
    Assert-Equal 'python' $bound.PythonCommand 'the agent call does not shift the URL into PythonCommand'
    Assert-Equal $false $bound.SkipAgentCall 'verify runs the agent call when asked'
    Assert-Equal $false $bound.SignedOut 'verify runs the full check by default'
    $bound = Invoke-PrivateCheck $stub 'https://lab.internal' $true $true | ConvertFrom-Json
    Assert-Equal $true $bound.SignedOut 'a Lab with sign-in gets the signed-out check'

    $originalPlatformDir = $platformDir
    $originalBootstrapDir = $bootstrapDir
    $platformDir = Join-Path $temporary 'platform'
    $bootstrapDir = Join-Path $temporary 'bootstrap'
    New-Item -ItemType Directory -Path $platformDir, $bootstrapDir | Out-Null
    try { Get-ExplicitPlatformInputs; throw 'missing terraform.tfvars.json accepted' } catch {
        if ($_.Exception.Message -notmatch 'fresh clone.*-Stage bootstrap first.*prepare-fresh-install\.ps1.*zero-to-first-reply\.md') { throw }
    }
    $zoneId = "/subscriptions/$subscription/resourceGroups/rg-state/providers/Microsoft.Network/privateDnsZones/privatelink.blob.core.windows.net"
    function Get-Native([string]$Command, [string[]]$Arguments) {
        if ($Arguments[1] -eq 'show') {
            Assert-Equal '-json' $Arguments[2] 'platform inspects existing state before choosing DNS ownership'
            return $script:platformState
        }
        Assert-Equal 'output,-raw,blob_private_dns_zone_id' (($Arguments | Select-Object -Skip 1) -join ',') 'platform reads the bootstrap zone output'
        $script:outputReads++
        $script:zoneOutput
    }
    function Initialize-PlatformRoot { $script:platformInitialized = $true }
    function Invoke-ReviewedApply([string]$Directory, [string]$Label, [string[]]$PlanArguments = @(), [scriptblock]$PlanCheck = $null) {
        $script:plannedLabel = $Label
        $script:plannedArguments = @($PlanArguments)
        $script:plannedCheck = $PlanCheck
    }
    $script:platformState = '{"format_version":"1.0"}'
    $script:outputReads = 0; $script:zoneOutput = $zoneId; $script:platformInitialized = $false
    Invoke-PlatformStage
    $overlayPath = Join-Path $platformDir 'terraform.tfvars'
    Assert-Equal $zoneId (Get-TfvarsValue $overlayPath 'blob_private_dns_zone_id') 'a new platform reuses the bootstrap zone'
    Assert-Equal 'westus3' (Get-TfvarsValue $overlayPath 'location') 'new platform inputs default to westus3'
    Assert-Equal 'aifnd' (Get-TfvarsValue $overlayPath 'base_name') 'new platform inputs preserve the default base name'
    Assert-Equal 'dev' (Get-TfvarsValue $overlayPath 'environment') 'new platform inputs preserve the default environment'
    $overlayText = Get-Content -LiteralPath $overlayPath -Raw
    Assert-Equal $true ($overlayText -match '(?m)^log_analytics_daily_quota_gb = 1$') 'new platform inputs cap Log Analytics ingestion'
    foreach ($nsgOption in 'enable_jumpbox_subnet_nsg', 'enable_private_endpoints_subnet_nsg', 'enable_agent_services_subnet_nsg') {
        Assert-Equal $true ($overlayText -match "(?m)^$nsgOption = true$") "new platform inputs turn on $nsgOption"
    }
    Assert-Equal 0 $script:plannedArguments.Count 'platform uses its ignored inputs without a committed var-file'
    Assert-Equal $true $script:platformInitialized 'platform initialization follows valid inputs'
    Assert-Equal 'platform' $script:plannedLabel 'the platform still uses the reviewed-plan path'
    Assert-Equal "${function:Assert-PlatformPlanKeepsExistingGroup}" "$script:plannedCheck" 'the platform plan is checked for empty state'
    & {
        function Get-Native([string]$Command, [string[]]$Arguments) {
            if ($Command -eq 'az') { Assert-Equal 'group,exists,--name,rg-aifnd-dev' (($Arguments | Select-Object -First 4) -join ','); return $script:groupExists }
            $script:groupPlan
        }
        $script:groupPlan = '{"resource_changes":[{"address":"azurerm_resource_group.this","change":{"actions":["create"],"after":{"name":"rg-aifnd-dev"}}}]}'
        $script:groupExists = 'false'
        Assert-PlatformPlanKeepsExistingGroup $platformDir 'plan.tfplan'
        $script:groupExists = 'true'
        try { Assert-PlatformPlanKeepsExistingGroup $platformDir 'plan.tfplan'; throw 'empty state against an existing group accepted' } catch {
            if ($_.Exception.Message -notmatch 'already exists.*empty or wrong state') { throw }
        }
        $script:groupPlan = '{"resource_changes":[{"address":"azurerm_resource_group.this","change":{"actions":["no-op"],"after":{"name":"rg-aifnd-dev"}}}]}'
        Assert-PlatformPlanKeepsExistingGroup $platformDir 'plan.tfplan'
    }
    $savedInputs = Get-Content -LiteralPath $overlayPath -Raw
    Invoke-PlatformStage
    Assert-Equal 1 $script:outputReads 'existing inputs do not require bootstrap output access'
    Assert-Equal $savedInputs (Get-Content -LiteralPath $overlayPath -Raw) 'existing shared-zone inputs are preserved'
    $BlobPrivateDnsZoneId = $zoneId
    Invoke-PlatformStage
    Assert-Equal $savedInputs (Get-Content -LiteralPath $overlayPath -Raw) 'repeating an explicit matching zone is safe'
    $BlobPrivateDnsZoneId = $zoneId.Replace('rg-state', 'rg-other-state')
    try { Invoke-PlatformStage; throw 'existing inputs accepted automatic migration' } catch {
        if ($_.Exception.Message -notmatch 'never overwritten') { throw }
    }
    Remove-Item -LiteralPath $overlayPath
    $BlobPrivateDnsZoneId = $zoneId
    Invoke-PlatformStage
    Assert-Equal 1 $script:outputReads 'an explicit shared zone does not require bootstrap state access'
    Assert-Equal $zoneId (Get-TfvarsValue $overlayPath 'blob_private_dns_zone_id') 'the explicit zone is wired into fresh inputs'
    Remove-Item -LiteralPath $overlayPath
    $BlobPrivateDnsZoneId = $null; $script:zoneOutput = ''
    $script:plannedLabel = $null
    try { Invoke-PlatformStage; throw 'missing zone accepted' } catch {
        if ($_.Exception.Message -notmatch 'valid blob DNS zone ID') { throw }
    }
    Assert-Equal $false (Test-Path -LiteralPath $overlayPath) 'a missing bootstrap output leaves no partial input file'
    Assert-Equal $null $script:plannedLabel 'a missing bootstrap output cannot reach the plan'
    $script:platformState = '{}'
    try { Invoke-PlatformStage; throw 'unknown state format accepted' } catch {
        if ($_.Exception.Message -notmatch 'platform state format') { throw }
    }
    Assert-Equal $false (Test-Path -LiteralPath $overlayPath) 'unknown state cannot be treated as a fresh deployment'
    $script:platformState = '{"format_version":"1.0","values":{"root_module":{"resources":[]}}}'
    try { Invoke-PlatformStage; throw 'existing state was silently adopted' } catch {
        if ($_.Exception.Message -notmatch 'Restore its reviewed inputs') { throw }
    }
    Assert-Equal $false (Test-Path -LiteralPath $overlayPath) 'existing state without inputs cannot silently change zone ownership'
    $script:platformState = '{"format_version":"1.0"}'
    $script:zoneOutput = $zoneId.Replace($subscription, '99999999-2222-3333-4444-555555555555')
    try { Invoke-PlatformStage; throw 'cross-subscription zone accepted' } catch {
        if ($_.Exception.Message -notmatch 'chosen subscription') { throw }
    }
    Assert-Equal $false (Test-Path -LiteralPath $overlayPath) 'cross-subscription DNS cannot leave an invalid overlay'
    $script:zoneOutput = $zoneId
    Set-Content -LiteralPath $overlayPath -Value "subscription_id = `"$subscription`"`n"
    $legacyInputs = Get-Content -LiteralPath $overlayPath -Raw
    Invoke-PlatformStage
    Assert-Equal $legacyInputs (Get-Content -LiteralPath $overlayPath -Raw) 'legacy inputs are not silently migrated'

    $StateResourceGroup = 'rg-custom-state'
    function Invoke-Native { }
    Invoke-BootstrapStage
    Assert-Equal 'rg-custom-state' (Get-TfvarsValue (Join-Path $bootstrapDir 'dev.tfvars') 'resource_group_name') 'bootstrap honors the chosen state resource group'
    Assert-Equal 'westus3' (Get-TfvarsValue (Join-Path $bootstrapDir 'dev.tfvars') 'location') 'bootstrap defaults to westus3'
    Remove-Item -LiteralPath $overlayPath
    $BaseName = 'custom'; $Environment = 'test'; $Location = 'southcentralus'
    Invoke-PlatformStage
    foreach ($regionInput in 'location', 'jumpbox_location', 'api_management_location') {
        Assert-Equal 'southcentralus' (Get-TfvarsValue $overlayPath $regionInput) "new platform inputs put $regionInput in the chosen region"
    }
    Assert-Equal 'custom' (Get-TfvarsValue $overlayPath 'base_name') 'new platform inputs honor the chosen base name'
    Assert-Equal 'test' (Get-TfvarsValue $overlayPath 'environment') 'new platform inputs honor the chosen environment'

    $originalLabDir = $labDir
    $labDir = Join-Path $temporary 'lab'
    New-Item -ItemType Directory -Path $labDir | Out-Null
    function Get-StateAccount { 'stexample' }
    function Initialize-Backend([string]$Directory, [string]$Key) { $script:labStateKey = $Key }
    function Test-LabAppExists { $false }
    Invoke-LabFoundationStage
    Assert-Equal 'lab-foundation' $script:plannedLabel 'foundation still uses the reviewed-plan path'
    Assert-Equal '-var-file=dev.tfvars,-var=bootstrap_only=true' ($script:plannedArguments -join ',') 'foundation uses only the ignored Lab inputs'
    Assert-Equal 'ai-foundry/workbench-test.tfstate' $script:labStateKey 'Lab backend uses the chosen environment'
    $labInputs = Get-Content -LiteralPath (Join-Path $labDir 'dev.tfvars') -Raw
    foreach ($expected in 'platform_state = {', 'resource_group_name  = "rg-custom-state"', 'storage_account_name = "stexample"', 'key                  = "ai-foundry/test.tfstate"') {
        if ($labInputs -notmatch [regex]::Escape($expected)) { throw "Lab platform-state connection lacks: $expected" }
    }
    Set-Content -LiteralPath (Join-Path $labDir 'image.auto.tfvars') -Value "image_digest = `"$digest`"`n"
    Invoke-LabStage
    Assert-Equal 'lab' $script:plannedLabel 'Lab still uses the reviewed-plan path'
    Assert-Equal '-var-file=dev.tfvars' ($script:plannedArguments -join ',') 'Lab uses only its ignored inputs'
    Assert-Equal $labInputs (Get-Content -LiteralPath (Join-Path $labDir 'dev.tfvars') -Raw) 'existing Lab inputs are preserved'
    $labDir = $originalLabDir
    $BaseName = 'aifnd'; $Environment = 'dev'
    $platformDir = $originalPlatformDir; $bootstrapDir = $originalBootstrapDir

    $entryAst = [Management.Automation.Language.Parser]::ParseFile((Resolve-Path $script), [ref]$null, [ref]$null)
    $dispatch = $entryAst.Find({
            param($node)
            $node -is [Management.Automation.Language.ForEachStatementAst] -and $node.Condition.Extent.Text -eq '$selected'
        }, $false)
    if (-not $dispatch) { throw 'Missing deployment stage dispatcher.' }
    $dispatchBlock = [scriptblock]::Create($dispatch.Extent.Text)
    $originalVerify = ${function:Invoke-VerifyStage}
    $originalAgents = ${function:Invoke-AgentsStage}
    function Invoke-PlatformStage { $script:dispatched.Add('platform') }
    function Invoke-ImageStage { $script:dispatched.Add('image') }
    function Invoke-VerifyStage { $script:dispatched.Add('verify') }
    function Invoke-AgentsStage { $script:dispatched.Add('agents') }
    foreach ($nonPlanStage in 'image', 'verify', 'agents') {
        $script:dispatched = [Collections.Generic.List[string]]::new()
        $script:PlanOnlyStopped = $false; $PlanOnly = [switch]$true
        $selected = @('platform', $nonPlanStage)
        . $dispatchBlock
        Assert-Equal 'platform' ($script:dispatched -join ',') "PlanOnly never runs $nonPlanStage, even when earlier plans have no changes"
    }
    $PlanOnly = [switch]$false
    $script:dispatched.Clear()
    $selected = @('platform', 'image')
    . $dispatchBlock
    Assert-Equal 'platform,image' ($script:dispatched -join ',') 'normal deployment still dispatches the image stage'
    Set-Item Function:Invoke-VerifyStage -Value $originalVerify
    Set-Item Function:Invoke-AgentsStage -Value $originalAgents

    # Runs the real verify stage with every external call replaced, to prove how it chooses the check's arguments.
    function Initialize-LabRoot { }
    $script:signInOutput = { throw 'Output "entra_sign_in_enabled" not found' }
    function Get-Native([string]$Command, [string[]]$Arguments) {
        if ($Arguments -contains 'entra_sign_in_enabled') { return & $script:signInOutput }
        'https://lab.internal'
    }
    function Test-PrivateHost { $true }
    function Invoke-PrivateCheck([string]$Path, [string]$Url, [bool]$SkipAgentCall, [bool]$SignedOut = $false) {
        $script:verifyCall = [pscustomobject]@{ Path = $Path; Url = $Url; SkipAgentCall = $SkipAgentCall; SignedOut = $SignedOut }
    }
    function Confirm-Apply([string]$Label) { $script:approvalAsked = $Label; $script:approval }
    foreach ($case in @(
            @{ Include = $false; Approve = $false; Asked = $false; Skip = $true; Name = 'default verify' },
            @{ Include = $true; Approve = $true; Asked = $true; Skip = $false; Name = 'approved agent call' })) {
        $script:verifyCall = $null; $script:approvalAsked = $null; $script:approval = $case.Approve
        $IncludeAgentCall = [switch]$case.Include
        Invoke-VerifyStage
        Assert-Equal $case.Skip $script:verifyCall.SkipAgentCall "$($case.Name) sets SkipAgentCall"
        Assert-Equal 'https://lab.internal' $script:verifyCall.Url "$($case.Name) passes the Lab URL"
        Assert-Equal 'test-private.ps1' (Split-Path -Leaf $script:verifyCall.Path) "$($case.Name) runs the private check"
        Assert-Equal $case.Asked ($null -ne $script:approvalAsked) "$($case.Name) asks for approval only for the billable call"
    }
    $script:verifyCall = $null; $script:approval = $false; $IncludeAgentCall = [switch]$true
    try { Invoke-VerifyStage; throw 'an unapproved agent call ran' } catch { if ($_.Exception.Message -notmatch 'not approved') { throw } }
    Assert-Equal $null $script:verifyCall 'a declined agent call never runs the check'
    $IncludeAgentCall = [switch]$false
    Assert-Equal $false $script:approvalAsked.Contains('sign') 'a Lab without the sign-in output is verified the old way'

    $script:signInOutput = { 'true' }
    $script:verifyCall = $null
    Invoke-VerifyStage 6>$null
    Assert-Equal $true $script:verifyCall.SignedOut 'a Lab with sign-in gets only the signed-out check'
    Assert-Equal $true $script:verifyCall.SkipAgentCall 'the signed-out check makes no model call'
    $script:verifyCall = $null; $script:approvalAsked = $null; $IncludeAgentCall = [switch]$true
    try { Invoke-VerifyStage; throw 'a signed-in Lab ran the agent call from outside' } catch { if ($_.Exception.Message -notmatch 'requires Microsoft Entra sign-in') { throw } }
    Assert-Equal $null $script:verifyCall 'a Lab with sign-in never sends the agent call from outside'
    Assert-Equal $null $script:approvalAsked 'it refuses before asking to approve a billable call'
    $IncludeAgentCall = [switch]$false
    $script:signInOutput = { 'false' }

    # Publication uses only test doubles; no process, Azure, or Terraform is invoked.
    function Initialize-PlatformRoot { }
    function Get-Native([string]$Command, [string[]]$Arguments) {
        switch (($Arguments | Select-Object -Skip 1) -join ',') {
            'output,-raw,foundry_project_endpoint' { return 'https://foundry-test.services.ai.azure.com/api/projects/project-test' }
            'output,-json' {
                $script:modelOutputReads++
                if ($script:failModelOutput) { throw 'Terraform output failed.' }
                return $script:agentOutputs
            }
            default { throw 'Unexpected Terraform output request.' }
        }
    }
    function Invoke-Native([string]$Command, [string[]]$Arguments) {
        if ($Arguments.Count -eq 1 -and $Arguments[0] -match 'deploy\.py$') {
            $script:publishedModels.Add($env:FOUNDRY_MODEL_NAME)
        }
        if ($Arguments.Count -ge 3 -and $Arguments[0] -match 'publish_flagship\.py$' -and $Arguments[1] -eq '--agent') {
            $script:publishedFlagships.Add("$($Arguments[2])@$($env:FOUNDRY_MODEL_NAME)")
        }
    }
    $Agent = @('basic-responses-agent')
    $script:approval = $true
    $script:modelOutputReads = 0
    $script:failModelOutput = $false
    $script:publishedModels = [Collections.Generic.List[string]]::new()
    $script:publishedFlagships = [Collections.Generic.List[string]]::new()
    $script:agentOutputs = $routerOutputs
    $stageOutput = (Invoke-AgentsStage 6>&1 | Out-String)
    if ($stageOutput -match 'private-sensitive-value') { throw 'Agent publication logged a sensitive Terraform output.' }
    Assert-Equal 'custom-router' $script:publishedModels[-1] 'agents stage publishes with the Router output'
    Assert-Equal 1 $script:modelOutputReads 'agents stage reads model outputs once'
    $script:agentOutputs = $fixedOutputs
    Invoke-AgentsStage
    Assert-Equal 'gpt-4.1' $script:publishedModels[-1] 'agents stage uses the fixed fallback for older state'
    $script:failModelOutput = $true
    $before = $script:publishedModels.Count
    try { Invoke-AgentsStage; throw 'failed Terraform output was ignored' } catch {
        if ($_.Exception.Message -notmatch 'Terraform output failed') { throw }
    }
    Assert-Equal $before $script:publishedModels.Count 'a Terraform output failure cannot publish an agent'
    $script:failModelOutput = $false
    $script:approval = $false
    try { Invoke-AgentsStage; throw 'unapproved publication ran' } catch {
        if ($_.Exception.Message -notmatch 'not approved') { throw }
    }
    Assert-Equal $before $script:publishedModels.Count 'a declined publication never starts'
    # Flagship agent dispatch through hosted-agents/publish_flagship.py (no Azure/Python invoked).
    $script:approval = $true
    $script:agentOutputs = $routerOutputs
    $script:publishedFlagships.Clear()
    $Agent = @('flagship')
    Invoke-AgentsStage
    Assert-Equal 'customer-support-escalation@custom-router,finance-contract-control@custom-router,document-intake@custom-router,purchasing-order-assistant@custom-router' ($script:publishedFlagships -join ',') 'flagship target expands and publishes all four Lab flagships'
    $script:publishedFlagships.Clear()
    $Agent = @('purchasing-order-assistant-agent')
    Invoke-AgentsStage
    Assert-Equal 'purchasing-order-assistant@custom-router' ($script:publishedFlagships -join ',') 'flagship agent name resolves to its catalog ID'

    $Agent = @('basic-responses-agent')
    $AgentModel = 'explicit-fixed'
    $script:modelOutputReads = 0
    Invoke-AgentsStage
    Assert-Equal 'explicit-fixed' $script:publishedModels[-1] 'explicit agent model overrides the Router'
    Assert-Equal 0 $script:modelOutputReads 'explicit agent model does not read all platform outputs'

    # Runner SSH key guard and existing dev.tfvars preservation on headless hosts.
    $emptyKeyFile = Join-Path $temporary 'empty.pub'
    Set-Content -LiteralPath $emptyKeyFile -Value '' -NoNewline
    $RunnerSshPublicKeyPath = $emptyKeyFile
    try { Get-RunnerSshPublicKey; throw 'empty SSH public key file was accepted' } catch {
        if ($_.Exception.Message -notmatch 'not an SSH public key') { throw }
    }
    $RunnerSshPublicKeyPath = $null
    $originalRunnerDir = $runnerDir
    $runnerDir = Join-Path $temporary 'runner'
    New-Item -ItemType Directory -Path $runnerDir | Out-Null
    Set-Content -LiteralPath (Join-Path $runnerDir 'dev.tfvars') -Value "subscription_id = `"$subscription`"`n"
    $originalAssertRunner = ${function:Assert-RunnerInputs}
    $originalAssertNat = ${function:Assert-ExistingRunnerNat}
    $originalGetKey = ${function:Get-RunnerSshPublicKey}
    function Assert-RunnerInputs { }
    function Assert-ExistingRunnerNat([string]$Group) { }
    function Get-RunnerSshPublicKey { throw 'Get-RunnerSshPublicKey should not run when runner/dev.tfvars already exists.' }
    function Get-Native([string]$Command, [string[]]$Arguments) {
        switch (($Arguments | Select-Object -Skip 1) -join ',') {
            'output,-raw,resource_group_name' { return 'rg-platform' }
            'output,-raw,management_virtual_network_name' { return 'vnet-jumpbox' }
            default { throw "Unexpected runner output request: $($Arguments -join ' ')" }
        }
    }
    Invoke-RunnerStage
    Assert-Equal 'runner' $script:plannedLabel 'existing runner dev.tfvars still runs reviewed plan without re-reading SSH key'
    Set-Item Function:Assert-RunnerInputs -Value $originalAssertRunner
    Set-Item Function:Assert-ExistingRunnerNat -Value $originalAssertNat
    Set-Item Function:Get-RunnerSshPublicKey -Value $originalGetKey
    $runnerDir = $originalRunnerDir

    $file = Join-Path $temporary 'x.tfvars'
    Set-Content -LiteralPath $file -Value "registry_name = `"abc123`"`n# image = `"no`""
    Assert-Equal 'abc123' (Get-TfvarsValue $file 'registry_name') 'tfvars value is read'
    Assert-Equal $null (Get-TfvarsValue $file 'missing') 'missing tfvars value is null'
    Write-NewFile $file 'overwritten' | Out-Null
    if ((Get-Content -LiteralPath $file -Raw) -match 'overwritten') { throw 'An existing input file was overwritten.' }

    # Model Router default parsing, explicit validation, and Assert-ModelQuota checks (no Azure or Terraform calls).
    $defaultRouter = Get-DefaultModelRouterDeployment
    Assert-Equal 'model-router' $defaultRouter.deployment_name 'real terraform/variables.tf default router name is parsed'
    Assert-Equal 'GlobalStandard' $defaultRouter.sku_name 'real terraform/variables.tf default router SKU is parsed'
    Assert-Equal 250 $defaultRouter.capacity 'real terraform/variables.tf default router capacity is parsed'
    Assert-Equal 'balanced' $defaultRouter.routing_mode 'real terraform/variables.tf default routing mode is parsed'
    Assert-Equal 17 $defaultRouter.models.Count 'real terraform/variables.tf default router parses all 17 non-Preview models'
    $sampleInputs = @{
        model_deployment = $null
        additional_model_deployments = @{}
    }
    $defaultReq = Resolve-ModelRouterQuotaRequirement $defaultRouter $sampleInputs
    Assert-Equal 'OpenAI.GlobalStandard.ModelRouter' $defaultReq.Name 'default router resolves to OpenAI.GlobalStandard.ModelRouter'
    Assert-Equal 250 $defaultReq.Capacity 'default router resolves to configured default capacity'

    $routerTfDir = Join-Path $temporary 'router-tf'
    New-Item -ItemType Directory -Path $routerTfDir | Out-Null
    Set-Content -LiteralPath (Join-Path $routerTfDir 'extra.tf') -Value @'
locals {
  expr = "${module.ai_foundry.ai_foundry_project_id["primary"]}/agents/${each.value}"
  note = <<-EOT
    variable "model_router_deployment" {
      default = null
    }
  EOT
}
'@
    Set-Content -LiteralPath (Join-Path $routerTfDir 'variables.tf') -Value @'
# variable "model_router_deployment" { default = null }
variable "model_router_deployment" {
  type = object({
    sku_name     = optional(string, "GlobalStandard")
    capacity     = optional(number, 10)
    routing_mode = optional(string, "balanced")
    models = list(object({
      format  = string
      name    = string
      version = string
    }))
  })
  default = {
    sku_name     = "DataZoneStandard"
    capacity     = 25
    routing_mode = "cost"
    models = [
      { format = "OpenAI", name = "gpt-4.1-mini", version = "2025-04-14" },
    ]
  }
}
'@
    $customDefault = Get-DefaultModelRouterDeployment $routerTfDir
    $customReq = Resolve-ModelRouterQuotaRequirement $customDefault $sampleInputs
    Assert-Equal 'OpenAI.DataZoneStandard.ModelRouter' $customReq.Name 'custom variables.tf default resolves DataZoneStandard ModelRouter quota'
    Assert-Equal 25 $customReq.Capacity 'custom variables.tf default resolves custom capacity'

    foreach ($overrideName in 'override.tf', 'router_override.tf', 'extra.tf.json') {
        $overridePath = Join-Path $routerTfDir $overrideName
        Set-Content -LiteralPath $overridePath -Value '{}'
        try {
            try { Get-DefaultModelRouterDeployment $routerTfDir; throw "$overrideName was accepted" } catch {
                if ($_.Exception.Message -notmatch 'Router capacity unresolved') { throw }
            }
        } finally { Remove-Item -LiteralPath $overridePath -Force }
    }

    Set-Content -LiteralPath (Join-Path $routerTfDir 'dup.tf') -Value 'variable "model_router_deployment" { default = null }'
    try {
        try { Get-DefaultModelRouterDeployment $routerTfDir; throw 'duplicate router variable was accepted' } catch {
            if ($_.Exception.Message -notmatch 'Router capacity unresolved') { throw }
        }
    } finally { Remove-Item -LiteralPath (Join-Path $routerTfDir 'dup.tf') -Force }

    Set-Content -LiteralPath (Join-Path $routerTfDir 'variables.tf') -Value 'variable "model_router_deployment" { default = null }'
    Assert-Equal $null (Get-DefaultModelRouterDeployment $routerTfDir) 'variables.tf default = null disables Model Router cleanly'

    foreach ($badTf in @(
            'variable "other" { default = 1 }',
            'variable "model_router_deployment" { type = any }',
            'variable "model_router_deployment" { default = var.other }',
            'variable "model_router_deployment" { default = 10 + 5 }',
            'variable "model_router_deployment" { default = { sku_name = "${var.sku}", capacity = 10, models = [{ format = "OpenAI", name = "gpt-4.1-mini", version = "2025-04-14" }] } }')) {
        Set-Content -LiteralPath (Join-Path $routerTfDir 'variables.tf') -Value $badTf
        try { Get-DefaultModelRouterDeployment $routerTfDir; throw "invalid HCL was accepted: $badTf" } catch {
            if ($_.Exception.Message -notmatch 'Router capacity unresolved') { throw }
        }
    }
    foreach ($nonObjectTf in @(
            'variable "model_router_deployment" { default = [] }',
            'variable "model_router_deployment" { default = [{ sku_name = "GlobalStandard", capacity = 10, models = [{ format = "OpenAI", name = "gpt-4.1-mini", version = "2025-04-14" }] }] }')) {
        Set-Content -LiteralPath (Join-Path $routerTfDir 'variables.tf') -Value $nonObjectTf
        $parsedNonObject = Get-DefaultModelRouterDeployment $routerTfDir
        if ($null -eq $parsedNonObject) { throw "non-object default unrolled to null: $nonObjectTf" }
        try { Resolve-ModelRouterQuotaRequirement $parsedNonObject $sampleInputs; throw "non-object default was accepted: $nonObjectTf" } catch {
            if ($_.Exception.Message -notmatch 'Router capacity unresolved') { throw }
        }
    }

    $validModels = @(@{ format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14' })
    $minimalExplicit = Resolve-ModelRouterQuotaRequirement @{ sku_name = 'DataZoneStandard'; capacity = 7; models = $validModels } $sampleInputs
    Assert-Equal 'OpenAI.DataZoneStandard.ModelRouter' $minimalExplicit.Name 'explicit router without optional deployment_name/routing_mode resolves cleanly'
    Assert-Equal 7 $minimalExplicit.Capacity 'explicit router preserves custom capacity'

    $triageOmittedModels = Resolve-ModelRouterQuotaRequirement @{ sku_name = 'GlobalStandard'; capacity = 6; routing_mode = 'cost' } $sampleInputs `
        -VariableName 'model_router_triage_deployment' -DefaultDeploymentName 'model-router-triage' -ExtraUsedNames @('model-router') -AllowOmittedModels
    Assert-Equal 'OpenAI.GlobalStandard.ModelRouter' $triageOmittedModels.Name 'triage router resolves GlobalStandard ModelRouter quota when optional models are omitted'
    Assert-Equal 6 $triageOmittedModels.Capacity 'triage router preserves explicit capacity'
    Assert-Equal 'model-router-triage' $triageOmittedModels.DeploymentName 'triage router uses default deployment name'
    try {
        Resolve-ModelRouterQuotaRequirement @{ deployment_name = 'MODEL-ROUTER'; sku_name = 'GlobalStandard'; capacity = 6 } $sampleInputs `
            -VariableName 'model_router_triage_deployment' -DefaultDeploymentName 'model-router-triage' -ExtraUsedNames @('model-router') -AllowOmittedModels
        throw 'triage router colliding with primary router name was accepted'
    } catch {
        if ($_.Exception.Message -notmatch 'Router capacity unresolved.*model_router_triage_deployment') { throw }
    }

    $collisionInputs = @{
        model_deployment = @{ deployment_name = 'gpt-4.1-mini'; format = 'OpenAI'; name = 'gpt-4.1-mini'; sku_name = 'GlobalStandard'; capacity = 1 }
        additional_model_deployments = @{
            'extra-slot' = @{ format = 'OpenAI'; name = 'gpt-4.1'; sku_name = 'GlobalStandard'; capacity = 1 }
        }
    }
    foreach ($badRouter in @(
            'model-router',
            10,
            $true,
            @{ capacity = 10; models = $validModels },
            @{ sku_name = 'Standard'; capacity = 10; models = $validModels },
            @{ sku_name = 'globalstandard'; capacity = 10; models = $validModels },
            @{ sku_name = 'GlobalStandard'; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = 0; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = -3; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = 1.5; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = $true; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = '10'; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = 10; routing_mode = 'fastest'; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = 10; deployment_name = 'bad name'; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = 10; deployment_name = 'GPT-4.1-MINI'; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = 10; deployment_name = 'EXTRA-SLOT'; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = 10; sku = 'GlobalStandard'; models = $validModels },
            @{ sku_name = 'GlobalStandard'; capacity = 10; models = @() },
            @{ sku_name = 'GlobalStandard'; capacity = 10; models = 'gpt-4.1-mini' },
            @{ sku_name = 'GlobalStandard'; capacity = 10; models = @{ format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14' } },
            @{ sku_name = 'GlobalStandard'; capacity = 10; models = @($null) },
            @{ sku_name = 'GlobalStandard'; capacity = 10; models = @(@{ format = 'OpenAI'; name = ' gpt-4.1-mini'; version = '2025-04-14' }) },
            @{ sku_name = 'GlobalStandard'; capacity = 10; models = @(@{ format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14'; extra = 'x' }) },
            @{ sku_name = 'GlobalStandard'; capacity = 10; models = @(
                    @{ format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14' },
                    @{ format = 'openai'; name = 'GPT-4.1-MINI'; version = '2025-04-14' }
                ) })) {
        try { Resolve-ModelRouterQuotaRequirement $badRouter $collisionInputs; throw 'invalid router configuration was accepted' } catch {
            if ($_.Exception.Message -notmatch 'Router capacity unresolved') { throw }
        }
    }

    $routerUsage = @(
        [pscustomobject]@{ name = @{ value = 'OpenAI.GlobalStandard.ModelRouter' }; limit = 300; currentValue = 50 },
        [pscustomobject]@{ name = @{ value = 'OpenAI.DataZoneStandard.ModelRouter' }; limit = 20; currentValue = 13 }
    )
    $routerQuotaOutput = (Assert-ModelQuota @($defaultReq, $minimalExplicit) $routerUsage 6>&1 | Out-String)
    if ($routerQuotaOutput -notmatch 'OpenAI\.GlobalStandard\.ModelRouter: 250 units free; configured capacity 250\.') {
        throw "Assert-ModelQuota did not report GlobalStandard ModelRouter capacity: $routerQuotaOutput"
    }
    if ($routerQuotaOutput -notmatch 'OpenAI\.DataZoneStandard\.ModelRouter: 7 units free; configured capacity 7\.') {
        throw "Assert-ModelQuota did not report DataZoneStandard ModelRouter capacity: $routerQuotaOutput"
    }
    if ($routerQuotaOutput -notmatch 'model-router module') {
        throw "Assert-ModelQuota did not note apply-time Terraform model-router verification: $routerQuotaOutput"
    }
    $routerUsage[0].currentValue = 51
    try { Assert-ModelQuota @($defaultReq) $routerUsage; throw 'insufficient router quota was accepted' } catch {
        if ($_.Exception.Message -notmatch 'OpenAI\.GlobalStandard\.ModelRouter has 249 units free; effective Terraform inputs request 250\.') { throw }
    }
    try { Assert-ModelQuota @($defaultReq) @($routerUsage[1]); throw 'missing router quota was accepted' } catch {
        if ($_.Exception.Message -notmatch 'expected one numeric quota entry for OpenAI\.GlobalStandard\.ModelRouter') { throw }
    }

    # End-to-end Test-Preflight check with test doubles (no Azure or Terraform invoked).
    & {
        $preflightPlatformDir = Join-Path $temporary 'preflight-platform'
        New-Item -ItemType Directory -Path $preflightPlatformDir | Out-Null
        Copy-Item -LiteralPath (Join-Path $originalPlatformDir 'variables.tf') -Destination (Join-Path $preflightPlatformDir 'variables.tf')
        $platformDir = $preflightPlatformDir
        $TerraformCommand = 'Invoke-FakeTerraform'
        $fakeTerraformVersion = '1.16.4'
        $fakeRegistered = $requiredProviders
        function Invoke-FakeTerraform {
            $global:LASTEXITCODE = 0
            "{`"terraform_version`":`"$fakeTerraformVersion`"}"
        }
        function az {
            $global:LASTEXITCODE = 0
            if ($args[0] -eq 'account') { return $subscription }
            if ($args[0] -eq 'provider') { return $fakeRegistered }
            throw "Unexpected az invocation: $($args -join ' ')"
        }
        function Get-Native([string]$Command, [string[]]$Arguments) {
            if ($Command -eq 'az' -and ($Arguments[0..2] -join ',') -eq 'cognitiveservices,usage,list') {
                return (@(
                        @{ name = @{ value = 'OpenAI.GlobalStandard.gpt-4.1-mini' }; limit = 10; currentValue = 0 },
                        @{ name = @{ value = 'OpenAI.GlobalStandard.ModelRouter' }; limit = 500; currentValue = 0 }
                    ) | ConvertTo-Json -Depth 5)
            }
            throw "Unexpected native command: $Command $($Arguments -join ' ')"
        }
        @{
            subscription_id = $subscription
            location = $Location
            model_deployment = @{ deployment_name = 'gpt-4.1-mini'; format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14'; sku_name = 'GlobalStandard'; capacity = 1 }
            additional_model_deployments = @{}
        } | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $preflightPlatformDir 'terraform.tfvars.json')
        $preflightRouterOutput = (Test-Preflight @('preflight') 3>&1 6>&1 | Out-String)
        if ($preflightRouterOutput -notmatch 'Microsoft\.Consumption is not registered.*az provider register --subscription \S+ --namespace Microsoft\.Consumption') {
            throw "Test-Preflight did not warn about an unregistered Microsoft.Consumption: $preflightRouterOutput"
        }
        if ($preflightRouterOutput -notmatch 'OpenAI\.GlobalStandard\.ModelRouter: 500 units free; configured capacity 250\.') {
            throw "Test-Preflight did not verify ModelRouter quota: $preflightRouterOutput"
        }
        if ($preflightRouterOutput -notmatch 'Preflight passed for the effective platform model and Model Router inputs\.') {
            throw "Test-Preflight did not report Model Router preflight summary: $preflightRouterOutput"
        }
        @{
            subscription_id = $subscription
            location = $Location
            model_deployment = @{ deployment_name = 'gpt-4.1-mini'; format = 'OpenAI'; name = 'gpt-4.1-mini'; version = '2025-04-14'; sku_name = 'GlobalStandard'; capacity = 1 }
            additional_model_deployments = @{}
            model_router_deployment = $null
        } | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $preflightPlatformDir 'terraform.tfvars.json')
        $fakeRegistered = @($requiredProviders) + 'Microsoft.Consumption'
        $preflightFixedOutput = (Test-Preflight @('preflight') 3>&1 6>&1 | Out-String)
        if ($preflightFixedOutput -match 'Microsoft\.Consumption') {
            throw "Test-Preflight warned about Microsoft.Consumption although it is registered: $preflightFixedOutput"
        }
        if ($preflightFixedOutput -notmatch 'Preflight passed for the explicit fixed-model inputs\.') {
            throw "Test-Preflight did not preserve fixed-model preflight summary: $preflightFixedOutput"
        }
        foreach ($badVersion in '1.16.3', '1.16.4-beta1', '1.17.2') {
            $fakeTerraformVersion = $badVersion
            try {
                Test-Preflight @('preflight') | Out-Null
                throw "Test-Preflight accepted unsupported Terraform version $badVersion"
            } catch {
                if ($_.Exception.Message -notmatch "Terraform $([regex]::Escape($badVersion)) found; the roots need ~> 1\.16\.4") { throw }
            }
        }
        $fakeTerraformVersion = '1.16.6'
        $preflightPatchOutput = (Test-Preflight @('preflight') 6>&1 | Out-String)
        if ($preflightPatchOutput -notmatch 'Preflight passed for the explicit fixed-model inputs\.') {
            throw "Test-Preflight rejected supported 1.16.x patch release 1.16.6: $preflightPatchOutput"
        }
    }
} finally {
    Remove-Item -LiteralPath $temporary -Recurse -Force
}

# scripts/install-tools.ps1 installs Terraform 1.16.x. These checks never download anything.
& {
    $installScript = Join-Path $PSScriptRoot '../../scripts/install-tools.ps1'
    $installParse = $null
    [void][Management.Automation.Language.Parser]::ParseFile((Resolve-Path $installScript), [ref]$null, [ref]$installParse)
    Assert-Equal 0 $installParse.Count 'install-tools.ps1 parses without errors'
    . $installScript

    foreach ($version in '1.16.4', '1.16.5', '1.16.10') { Assert-Equal $true ([bool](Test-TerraformPin $version)) "Terraform $version is accepted" }
    foreach ($version in '1.16.3', '1.17.0', '1.17.2', '1.15.9', '1.16.4-beta1', '2.0.0', '') { Assert-Equal $false ([bool](Test-TerraformPin $version)) "Terraform '$version' is rejected" }

    $hash = 'A' * 64
    $sums = @("$('b' * 64)  terraform_1.16.4_linux_amd64.zip", "$hash  terraform_1.16.4_windows_amd64.zip", "$('c' * 64) *terraform_1.16.4_darwin_arm64.zip")
    Assert-Equal ('a' * 64) (Get-ExpectedHash $sums 'terraform_1.16.4_windows_amd64.zip') 'the checksum for the named file is returned in lower case'
    Assert-Equal ('c' * 64) (Get-ExpectedHash $sums 'terraform_1.16.4_darwin_arm64.zip') 'a binary-mode * marker is ignored'
    try { Get-ExpectedHash $sums 'terraform_1.16.4_windows_arm64.zip' | Out-Null; throw 'a missing checksum entry was accepted' } catch {
        if ($_.Exception.Message -notmatch 'no entry for terraform_1\.16\.4_windows_arm64\.zip') { throw }
    }
    if ((Get-TerraformPlatform) -notmatch '^(windows_amd64|(linux|darwin)_(amd64|arm64))$') { throw 'Get-TerraformPlatform returned an unexpected value.' }
    Assert-Equal 'windows_amd64' (Get-TerraformPlatform 'Arm64' 'windows') 'Windows on Arm gets the amd64 build'
    Assert-Equal 'linux_arm64' (Get-TerraformPlatform 'Arm64' 'linux') 'Linux on Arm gets the arm64 build'
    Assert-Equal 'darwin_arm64' (Get-TerraformPlatform 'Arm64' 'darwin') 'Apple silicon gets the arm64 build'

    $installRoot = Join-Path ([IO.Path]::GetTempPath()) ('install-tools-test-' + [guid]::NewGuid().ToString('N'))
    try {
        New-Item -ItemType Directory -Path $installRoot | Out-Null
        foreach ($case in @{ Machine = 0xAA64; Arm64 = $true }, @{ Machine = 0x8664; Arm64 = $false }) {
            $header = [byte[]]::new(70)
            $header[0] = 0x4D; $header[1] = 0x5A; $header[0x3C] = 64
            [BitConverter]::GetBytes([uint16]$case.Machine).CopyTo($header, 68)
            $sample = Join-Path $installRoot 'sample.exe'
            [IO.File]::WriteAllBytes($sample, $header)
            Assert-Equal $case.Arm64 (Test-WindowsArm64Binary $sample) "the CPU of a $('0x{0:X}' -f $case.Machine) .exe is read from its header"
        }
        Remove-Item -LiteralPath $installRoot -Recurse -Force
        & $installScript -WhatIf -InstallRoot $installRoot | Out-Null
        Assert-Equal $false (Test-Path -LiteralPath $installRoot) '-WhatIf creates nothing'
        foreach ($badVersion in '1.17.2', '1.16.3', '1.16') {
            try { & $installScript -WhatIf -InstallRoot $installRoot -TerraformVersion $badVersion | Out-Null; throw "install-tools.ps1 accepted $badVersion" } catch {
                if ($_.Exception.Message -notmatch 'does not match') { throw }
            }
        }
        Assert-Equal $false (Test-Path -LiteralPath $installRoot) 'a rejected version creates nothing'
    } finally {
        Remove-Item -LiteralPath $installRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}

& {
    . (Join-Path $PSScriptRoot '../../scripts/migrate-platform-state.ps1') `
        -Subscription $subscription -StateAccount stexample -StateContainer tfstate -Environment test
    $fixture = Join-Path ([IO.Path]::GetTempPath()) ('platform-migration-test-' + [guid]::NewGuid().ToString('N'))
    $platformDir = Join-Path $fixture 'checkout/terraform'
    $BackupDirectory = Join-Path $fixture 'recovery'
    $source = Join-Path $platformDir 'terraform.tfstate'
    $snapshot = '{"version":4,"lineage":"fictional-platform","serial":5,"resources":[{"mode":"managed","type":"azurerm_resource_group","name":"this","instances":[{}]},{"module":"module.example","mode":"managed","type":"terraform_data","name":"fixture","instances":[{"index_key":"one"},{"index_key":"two"}]}]}'
    $mock = @{ Approved = $false; Exists = 'false'; Pull = $snapshot; InitCalls = 0; Reads = 0 }

    function Confirm-StateMigration($Target, $BackupPath) {
        Assert-Equal "$subscription/rg-tfstate/stexample/tfstate/ai-foundry/test.tfstate" $Target 'review shows the exact destination'
        Assert-Equal $BackupDirectory (Split-Path -Parent $BackupPath) 'review shows the protected recovery location'
        $mock.Approved
    }
    function Get-StateAccount { 'stexample' }
    function Test-PrivateHost($HostName) { $HostName -eq 'stexample.blob.core.windows.net' }
    function Get-Native($Command, $Arguments) {
        if ($Command -eq 'az') {
            $mock.Reads++
            if (($Arguments -join ' ') -notlike 'storage blob exists *--name ai-foundry/test.tfstate *--auth-mode login *') {
                throw 'Unexpected Azure blob check.'
            }
            return $mock.Exists
        }
        Assert-Equal "-chdir=$platformDir|state|pull" ($Arguments -join '|') 'verification reads state from the initialized platform root'
        $mock.Pull
    }
    function Invoke-Native($Command, $Arguments) {
        Assert-Equal 'terraform' $Command 'migration uses Terraform'
        Assert-Equal "-chdir=$platformDir|init|-migrate-state|-backend-config=backend.hcl|-input=true" ($Arguments -join '|') 'migration is interactive and uses the generated config'
        $copies = @(Get-ChildItem -LiteralPath $BackupDirectory -Filter '*.tfstate')
        Assert-Equal ($mock.InitCalls + 1) $copies.Count 'a new recovery copy exists before each init'
        foreach ($file in $copies) {
            Assert-Equal (Get-FileHash -LiteralPath $source).Hash (Get-FileHash -LiteralPath $file.FullName).Hash 'recovery copy matches original state'
        }
        Assert-BackendConfig (Join-Path $platformDir 'backend.hcl') 'ai-foundry/test.tfstate'
        $mock.InitCalls++
    }
    function Assert-MigrationFails($ExpectedMessage) {
        try {
            Move-PlatformState
            throw 'Unexpected migration success.'
        } catch {
            if ($_.Exception.Message -notlike "*$ExpectedMessage*") { throw }
        }
    }

    try {
        New-Item -ItemType Directory -Path $platformDir, $BackupDirectory | Out-Null
        Set-Content -LiteralPath $source -Value $snapshot
        try {
            Initialize-Backend $platformDir 'ai-foundry/test.tfstate'
            throw 'Normal deploy accepted local state.'
        } catch {
            # This first guard is followed by the local-state guard once initialization is approved.
            if ($_.Exception.Message -notlike '*-ApproveBackendInitialization*') { throw }
        }
        $ApproveBackendInitialization = $true
        try {
            Initialize-Backend $platformDir 'ai-foundry/test.tfstate'
            throw 'Normal deploy accepted local state.'
        } catch {
            if ($_.Exception.Message -notlike '*Automatic migration is forbidden*') { throw }
        }
        Assert-MigrationFails '-ApproveStateMigration'
        $ApproveStateMigration = $true
        Assert-MigrationFails 'State migration was not approved.'
        Assert-Equal 0 $mock.Reads 'no remote blob check before approval'
        $mock.Approved = $true
        $mock.Exists = 'true'
        Assert-MigrationFails 'Never migrate over an existing platform state blob.'
        Assert-Equal 0 $mock.InitCalls 'an occupied key blocks init'
        Assert-Equal 0 @(Get-ChildItem -LiteralPath $BackupDirectory).Count 'a rejected migration does not create a backup'

        $mock.Exists = 'false'
        $mock.Pull = $snapshot.Replace('"index_key":"two"', '"index_key":"three"')
        Assert-MigrationFails 'local: 3; remote: 3'
        $mock.Pull = $snapshot.Replace(',{"index_key":"two"}', '')
        Assert-MigrationFails 'local: 3; remote: 2'
        $mock.Pull = $snapshot
        Move-PlatformState
        Assert-Equal 3 $mock.InitCalls 'matching state completes migration'
        Assert-Equal $true (Test-Path -LiteralPath $source) 'the helper does not remove any local state'
    } finally {
        if (Test-Path -LiteralPath $fixture) { Remove-Item -LiteralPath $fixture -Recurse -Force }
    }
}

Write-Host 'deploy.ps1 and platform state migration helper checks passed.'
