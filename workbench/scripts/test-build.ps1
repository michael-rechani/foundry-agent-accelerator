$ErrorActionPreference = 'Stop'
$buildTestState = @{
    Failure = $null
    InvalidDigest = $false
    MismatchedDigest = $false
    PushedConfig = $null
    PublicAccess = 'Disabled'
    PublicMode = $false
    SmokeMode = $false
    NoSbom = $false
    NoProvenance = $false
    FailPulledRun = $false
    Commands = [System.Collections.Generic.List[string]]::new()
}
$testDigest = 'example.azurecr.io/workbench@sha256:' + ('a' * 64)
$testImageId = 'c' * 64
$workbenchDir = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'image-context.ps1')

# Every workbench module or package that app.py imports, directly or through another module.
function Get-LocalModuleClosure {
    $seen = [System.Collections.Generic.HashSet[string]]::new()
    $queue = [System.Collections.Generic.Queue[string]]::new()
    $queue.Enqueue('app')
    while ($queue.Count) {
        $name = $queue.Dequeue()
        if (-not $seen.Add($name)) { continue }
        $source = if (Test-Path -LiteralPath (Join-Path $workbenchDir "$name.py")) { Join-Path $workbenchDir "$name.py" } else { Get-ChildItem -LiteralPath (Join-Path $workbenchDir $name) -Filter '*.py' -Recurse | Select-Object -ExpandProperty FullName }
        foreach ($line in Get-Content -LiteralPath $source) {
            $imported = if ($line -match '^\s*from\s+(\w+)') { $Matches[1] }
            elseif ($line -match '^\s*import\s+(.+)$') { $Matches[1] -split ',' | ForEach-Object { ($_.Trim() -split '[\s.]')[0] } }
            foreach ($module in $imported) {
                if ($module -and ((Test-Path -LiteralPath (Join-Path $workbenchDir "$module.py")) -or (Test-Path -LiteralPath (Join-Path $workbenchDir "$module/__init__.py")))) { $queue.Enqueue($module) }
            }
        }
    }
    $seen
}

function az {
    $operation = "az $($args[0]) $($args[1])"
    $buildTestState.Commands.Add($operation)
    $global:LASTEXITCODE = 0
    if ($buildTestState.Failure -eq $operation) {
        $global:LASTEXITCODE = 1
        return
    }
    switch ($operation) {
        'az acr show' {
            if ($buildTestState.PublicMode) { $buildTestState.PublicAccess } else { 'example.azurecr.io' }
        }
        'az acr build' {}
        'az acr login' {}
        'az acr repository' {
            if ($buildTestState.InvalidDigest) { 'latest' } else { 'sha256:' + ('a' * 64) }
        }
        'az acr manifest' {
            if ($args -notcontains ('workbench@sha256:' + ('a' * 64))) { throw 'Manifest lookup must use the pushed digest' }
            $buildTestState.PushedConfig
        }
        default { throw "Unexpected Azure operation: $operation" }
    }
}

function docker {
    $operation = if ($args[0] -eq 'buildx') { "docker buildx $($args[1])" } else { "docker $($args[0])" }
    $buildTestState.Commands.Add($operation)
    $global:LASTEXITCODE = 0
    if ($buildTestState.Failure -eq $operation) {
        $global:LASTEXITCODE = 1
        return
    }
    switch ($operation) {
        'docker build' {
            $stage = $args[-1]
            $expected = @(Get-ImageContextFile $workbenchDir) + @('agent_runtime', 'agent_templates', 'basic_agent_source', 'benchmark_core', 'experiment_reports', 'frontend')
            $actual = @(Get-ChildItem -LiteralPath $stage -Force | Select-Object -ExpandProperty Name)
            if (Compare-Object $expected $actual) { throw 'Unexpected build context contents' }
            foreach ($module in Get-LocalModuleClosure) {
                if (!(Test-Path (Join-Path $stage "$module.py")) -and !(Test-Path (Join-Path $stage "$module/__init__.py"))) { throw "Build context is missing $module, which app.py imports" }
            }
            if (!(Test-Path (Join-Path $stage 'frontend/src'))) { throw 'Frontend source not staged' }
            if (Test-Path (Join-Path $stage 'frontend/public')) { throw 'Unexpected frontend public files staged' }
            $runtimeFiles = @(Get-ChildItem -LiteralPath (Join-Path $stage 'agent_runtime') -Force | Select-Object -ExpandProperty Name)
            if (Compare-Object @('main.py', 'demo_tools.py', 'mcp_client.py', 'router_context.py', 'requirements.txt') $runtimeFiles) { throw 'Unexpected hosted runtime bundle contents' }
            $basicAgentFiles = @(Get-ChildItem -LiteralPath (Join-Path $stage 'basic_agent_source') -Force | Select-Object -ExpandProperty Name)
            if (Compare-Object @('main.py', 'requirements.txt', 'instructions.md') $basicAgentFiles) { throw 'Unexpected basic agent source contents' }
            $templateFiles = @(Get-ChildItem -LiteralPath (Join-Path $stage 'agent_templates') -Force | Select-Object -ExpandProperty Name)
            if (Compare-Object (@(Get-ChildItem -LiteralPath (Join-Path $workbenchDir 'agent_templates') -Filter '*.py' -Name) + 'agents') $templateFiles) { throw 'Unexpected agent templates package contents' }
            $agentFiles = @(Get-ChildItem -LiteralPath (Join-Path $stage 'agent_templates/agents') -Force | Select-Object -ExpandProperty Name)
            if (Compare-Object @(Get-ChildItem -LiteralPath (Join-Path $workbenchDir 'agent_templates/agents') -Filter '*.json' -Name) $agentFiles) { throw 'Unexpected library agent files' }
            $coreFiles = @(Get-ChildItem -LiteralPath (Join-Path $stage 'benchmark_core') -Force | Select-Object -ExpandProperty Name)
            if (Compare-Object (@(Get-ChildItem -LiteralPath (Join-Path $workbenchDir 'benchmark_core') -Filter '*.py' -Name) + 'data') $coreFiles) { throw 'Unexpected benchmark core package contents' }
            $coreData = @(Get-ChildItem -LiteralPath (Join-Path $stage 'benchmark_core/data') -Force | Select-Object -ExpandProperty Name)
            if ($coreData.Count -eq 0 -or (Compare-Object @(Get-ChildItem -LiteralPath (Join-Path $workbenchDir 'benchmark_core/data') -Filter '*.json' -Name) $coreData)) { throw 'Unexpected benchmark core data files' }
            $reportFiles = @(Get-ChildItem -LiteralPath (Join-Path $stage 'experiment_reports') -Force | Select-Object -ExpandProperty Name)
            $sourceReports = @(Get-ChildItem -LiteralPath (Join-Path $workbenchDir 'experiment_reports') -Filter '*.json' -Name)
            if ($reportFiles.Count -eq 0 -or (Compare-Object $sourceReports $reportFiles)) { throw 'Unexpected experiment report files' }
        }
        'docker run' {
            if ($buildTestState.FailPulledRun -and $args -contains $testDigest) {
                $global:LASTEXITCODE = 1
                return
            }
            if ($buildTestState.SmokeMode -and ($args -notcontains '--network' -or $args -notcontains 'none')) {
                throw 'Smoke imports must run without a network'
            }
            if ($args[-1] -notmatch 'os.getuid\(\) != 0') { throw 'Missing non-root validation' }
            if ($args[-1] -notmatch 'agent_publisher.runtime_package\(\)') { throw 'Missing hosted runtime package validation' }
            if ($args[-1] -notmatch 'agent_bundle.agent_package\(\)') { throw 'Missing hosted agent bundle source validation' }
            if ($args[-1] -notmatch "import_module\(m\.stem\) for m in sorted\(Path\('\.'\)\.glob\('\*\.py'\)\)") {
                throw 'Image validation must import every module in the image'
            }
            if ($args[-1].Contains('"') -or $args[-1] -notmatch "Path\('agents.json'\)" -or
                $args[-1] -notmatch "Path\('static/index.html'\)") {
                throw 'Image validation command must preserve Python literals through Windows native argument passing'
            }
        }
        'docker push' {}
        'docker buildx version' {}
        'docker buildx build' {
            foreach ($flag in @('--sbom=true', '--provenance=mode=max', '--push')) {
                if ($args -notcontains $flag) { throw "Attested build is missing $flag" }
            }
            if ($args -notcontains 'linux/amd64') { throw 'Attested build must target linux/amd64' }
        }
        'docker buildx imagetools' {
            if ($args[2] -ne 'inspect' -or $args[3] -ne $testDigest) { throw 'Attestations must be read from the pushed digest' }
            switch ($args[-1]) {
                '{{ json .SBOM.SPDX }}' { if ($buildTestState.NoSbom) { 'null' } else { '{"SPDXID": "SPDXRef-DOCUMENT"}' } }
                '{{ json .Provenance.SLSA }}' { if ($buildTestState.NoProvenance) { 'null' } else { '{"buildDefinition": {}}' } }
                default { throw 'Unexpected attestation query' }
            }
        }
        'docker image' {
            $olderDigest = 'example.azurecr.io/workbench@sha256:' + ('b' * 64)
            $digests = @(if ($buildTestState.MismatchedDigest) { $olderDigest } else { $olderDigest, $testDigest })
            (ConvertTo-Json -InputObject $digests -Compress) + " $testImageId"
        }
        'docker pull' {
            if ($args[-1] -ne $testDigest) { throw 'Pull must verify the immutable digest' }
        }
        default { throw "Unexpected Docker operation: $operation" }
    }
}

$expectedCommands = @('az acr show', 'az acr login', 'docker build', 'docker run', 'docker push', 'az acr repository', 'docker image', 'docker pull')
$podmanCommands = @('az acr show', 'az acr login', 'docker build', 'docker run', 'docker push', 'az acr repository', 'docker image', 'az acr manifest', 'docker pull')
$cases = @(
    @{ Name = 'private build succeeds'; Failure = $null; Error = $null },
    @{ Name = 'registry lookup failure'; Failure = 'az acr show'; Error = 'Registry lookup failed' },
    @{ Name = 'registry login failure'; Failure = 'az acr login'; Error = 'Registry login failed' },
    @{ Name = 'build failure'; Failure = 'docker build'; Error = 'Local image build failed' },
    @{ Name = 'image validation failure'; Failure = 'docker run'; Error = 'Image validation failed' },
    @{ Name = 'push failure'; Failure = 'docker push'; Error = 'Image push failed' },
    @{ Name = 'digest lookup failure'; Failure = 'az acr repository'; Error = 'Image digest lookup failed' },
    @{ Name = 'invalid digest'; Failure = $null; InvalidDigest = $true; Error = 'Image digest lookup failed' },
    @{ Name = 'local digest lookup failure'; Failure = 'docker image'; Error = 'Pushed image digest does not match the local build' },
    @{ Name = 'Podman push with matching config digest'; Failure = $null; MismatchedDigest = $true; PushedConfig = "sha256:$testImageId"; Error = $null; Commands = $podmanCommands },
    @{ Name = 'mismatched pushed digest and config'; Failure = $null; MismatchedDigest = $true; PushedConfig = 'sha256:' + ('d' * 64); Error = 'Pushed image digest does not match the local build'; Commands = $podmanCommands },
    @{ Name = 'pushed manifest lookup failure'; Failure = 'az acr manifest'; MismatchedDigest = $true; Error = 'Pushed image digest does not match the local build'; Commands = $podmanCommands },
    @{ Name = 'pull failure'; Failure = 'docker pull'; Error = 'Image pull verification failed' }
)

foreach ($case in $cases) {
    $buildTestState.Failure = $case.Failure
    $buildTestState.InvalidDigest = $case.InvalidDigest -eq $true
    $buildTestState.MismatchedDigest = $case.MismatchedDigest -eq $true
    $buildTestState.PushedConfig = $case.PushedConfig
    $buildTestState.Commands.Clear()
    $caseCommands = if ($case.Commands) { $case.Commands } else { $expectedCommands }
    $output = [System.Collections.Generic.List[string]]::new()
    $failure = $null
    try {
        & (Join-Path $PSScriptRoot 'build.ps1') -Private -Subscription '00000000-0000-0000-0000-000000000001' -Registry 'example' -Tag 'test-only' |
            ForEach-Object { $output.Add("$_") }
    } catch {
        $failure = $_.Exception.Message
    }
    if ($case.Error) {
        if ($failure -ne $case.Error) { throw "Unexpected failure for $($case.Name): $failure" }
        if ($output -contains 'PRIVATE_BUILD_PUSH_AND_PULL_VERIFIED=True') { throw 'Failed build reported success' }
        $lastCommand = if ($case.InvalidDigest) { 'az acr repository' } elseif ($case.Commands) { 'az acr manifest' } elseif ($case.MismatchedDigest) { 'docker image' } else { $case.Failure }
        $expectedCount = [array]::IndexOf($caseCommands, $lastCommand) + 1
    } else {
        if ($failure) { throw $failure }
        if ($output -notcontains $testDigest -or $output -notcontains 'PRIVATE_BUILD_PUSH_AND_PULL_VERIFIED=True') {
            throw 'Successful build did not report its verified digest'
        }
        $expectedCount = $caseCommands.Count
    }
    if (($buildTestState.Commands -join ',') -ne ($caseCommands[0..($expectedCount - 1)] -join ',')) {
        throw "Unexpected command order for $($case.Name)"
    }
    Write-Output "PASS: $($case.Name)"
}
$global:LASTEXITCODE = 0

$attestCommands = @('docker buildx version', 'az acr show', 'az acr login', 'docker build', 'docker run', 'docker buildx build', 'az acr repository', 'docker pull', 'docker run', 'docker buildx imagetools', 'docker buildx imagetools')
$attestCases = @(
    @{ Name = 'attested build succeeds'; Count = 11; Error = $null },
    @{ Name = 'attested build without docker buildx'; Failure = 'docker buildx version'; Count = 1; Error = '-Attest needs docker buildx. Podman and the classic docker builder cannot write attestations.' },
    @{ Name = 'attested build local validation failure'; Failure = 'docker run'; Count = 5; Error = 'Image validation failed' },
    @{ Name = 'attested build and push failure'; Failure = 'docker buildx build'; Count = 6; Error = 'Attested image build and push failed' },
    @{ Name = 'attested digest lookup failure'; Failure = 'az acr repository'; Count = 7; Error = 'Image digest lookup failed' },
    @{ Name = 'attested pull failure'; Failure = 'docker pull'; Count = 8; Error = 'Image pull verification failed' },
    @{ Name = 'pulled image validation failure'; FailPulledRun = $true; Count = 9; Error = 'Pulled image validation failed' },
    @{ Name = 'missing SBOM attestation'; NoSbom = $true; Count = 10; Error = 'Pushed image has no SBOM attestation' },
    @{ Name = 'missing provenance attestation'; NoProvenance = $true; Count = 11; Error = 'Pushed image has no provenance attestation' }
)
foreach ($case in $attestCases) {
    $buildTestState.Failure = $case.Failure
    $buildTestState.InvalidDigest = $false
    $buildTestState.MismatchedDigest = $false
    $buildTestState.PushedConfig = $null
    $buildTestState.NoSbom = $case.NoSbom -eq $true
    $buildTestState.NoProvenance = $case.NoProvenance -eq $true
    $buildTestState.FailPulledRun = $case.FailPulledRun -eq $true
    $buildTestState.Commands.Clear()
    $output = [System.Collections.Generic.List[string]]::new()
    $failure = $null
    try {
        & (Join-Path $PSScriptRoot 'build.ps1') -Private -Attest -Subscription '00000000-0000-0000-0000-000000000001' -Registry 'example' -Tag 'test-only' |
            ForEach-Object { $output.Add("$_") }
    } catch {
        $failure = $_.Exception.Message
    }
    if ($failure -ne $case.Error) { throw "Unexpected failure for $($case.Name): $failure" }
    if (($buildTestState.Commands -join ',') -ne ($attestCommands[0..($case.Count - 1)] -join ',')) { throw "Unexpected command order for $($case.Name)" }
    if ($case.Error) {
        if ($output -contains 'IMAGE_SBOM_AND_PROVENANCE_VERIFIED=True') { throw 'Failed attested build reported success' }
    } elseif ($output -notcontains $testDigest -or $output -notcontains 'PRIVATE_BUILD_PUSH_AND_PULL_VERIFIED=True' -or $output -notcontains 'IMAGE_SBOM_AND_PROVENANCE_VERIFIED=True') {
        throw 'Successful attested build did not report its verified digest and attestations'
    }
    Write-Output "PASS: $($case.Name)"
}
$buildTestState.Failure = $null
$buildTestState.NoSbom = $false
$buildTestState.NoProvenance = $false
$buildTestState.FailPulledRun = $false
$buildTestState.Commands.Clear()
$failure = $null
try { & (Join-Path $PSScriptRoot 'build.ps1') -Attest -Subscription '00000000-0000-0000-0000-000000000001' -Registry 'example' -Tag 'test-only' | Out-Null } catch { $failure = $_.Exception.Message }
if ($failure -ne '-Attest needs -Private. az acr build cannot write SBOM or provenance attestations.' -or $buildTestState.Commands.Count) {
    throw 'Attestations must be rejected before any Azure or Docker call when the build is not private'
}
Write-Output 'PASS: attestations need a private build'
$global:LASTEXITCODE = 0

$buildTestState.PublicMode = $true
$buildTestState.Failure = $null
foreach ($access in @('Disabled', 'Enabled')) {
    $buildTestState.PublicAccess = $access
    $buildTestState.Commands.Clear()
    $failure = $null
    try {
        & (Join-Path $PSScriptRoot 'build.ps1') -Subscription '00000000-0000-0000-0000-000000000001' -Registry 'example' -Tag 'test-only' | Out-Null
    } catch {
        $failure = $_.Exception.Message
    }
    if ($access -eq 'Disabled') {
        if ($failure -ne 'ACR Tasks requires an explicitly public registry; use -Private for private builds' -or
            ($buildTestState.Commands -join ',') -ne 'az acr show') {
            throw 'Private registry must reject ACR Tasks before submitting a build'
        }
    } elseif ($failure -or ($buildTestState.Commands -join ',') -ne 'az acr show,az acr build') {
        throw 'Explicitly public registry build path failed'
    }
    Write-Output "PASS: ACR Tasks with public access $access"
}
$parameters = (Get-Command (Join-Path $PSScriptRoot 'build.ps1')).Parameters
foreach ($name in @('Subscription', 'Registry', 'Tag')) {
    if (-not @($parameters[$name].Attributes | Where-Object { $_ -is [System.Management.Automation.ParameterAttribute] -and $_.Mandatory }).Count) {
        throw "Build target must be explicit: $name"
    }
}
Write-Output 'PASS: build targets are mandatory'
if (-not $parameters['Attest'] -or $parameters['Attest'].ParameterType -ne [switch] -or
    @($parameters['Attest'].Attributes | Where-Object { $_ -is [System.Management.Automation.ParameterAttribute] -and $_.Mandatory }).Count) {
    throw 'Attestations must be an optional switch so the default build is unchanged'
}
Write-Output 'PASS: attestations are opt-in'

$buildTestState.SmokeMode = $true
foreach ($case in @(
        @{ Failure = $null; Error = $null; Commands = 'docker build,docker run' },
        @{ Failure = 'docker build'; Error = 'Local smoke image build failed'; Commands = 'docker build' },
        @{ Failure = 'docker run'; Error = 'Smoke image import validation failed'; Commands = 'docker build,docker run' })) {
    $buildTestState.Failure = $case.Failure
    $buildTestState.Commands.Clear()
    $failure = $null
    $output = @()
    try { $output = @(& (Join-Path $PSScriptRoot 'build.ps1') -SmokeOnly) } catch { $failure = $_.Exception.Message }
    if ($failure -ne $case.Error) { throw "Unexpected smoke outcome: $failure" }
    if (($buildTestState.Commands -join ',') -ne $case.Commands) { throw 'Smoke must never authenticate, contact Azure, push, or run after a failed build' }
    if (-not $failure -and $output -notcontains 'LOCAL_IMAGE_IMPORT_SMOKE_PASSED=True') { throw 'Smoke did not report a successful import' }
    if ($failure -and $output -contains 'LOCAL_IMAGE_IMPORT_SMOKE_PASSED=True') { throw 'Failed smoke reported success' }
}
Write-Output 'PASS: credential-free image smoke and failure boundaries'
$buildTestState.Commands.Clear()
$failure = $null
try { & (Join-Path $PSScriptRoot 'build.ps1') -SmokeOnly:$false } catch { $failure = $_.Exception.Message }
if ($failure -ne 'SmokeOnly must be true; no deployment target was selected.' -or $buildTestState.Commands.Count) {
    throw 'A false smoke switch must not fall through to an Azure operation'
}
$global:LASTEXITCODE = 0