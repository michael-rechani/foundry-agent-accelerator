[CmdletBinding(DefaultParameterSetName = 'Deploy')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Deploy')][ValidatePattern('^[0-9a-fA-F-]{36}$')][string]$Subscription,
    [Parameter(Mandatory, ParameterSetName = 'Deploy')][ValidatePattern('^[a-z0-9]{5,50}$')][string]$Registry,
    [Parameter(Mandatory, ParameterSetName = 'Deploy')][ValidatePattern('^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$')][string]$Tag,
    [Parameter(ParameterSetName = 'Deploy')][switch]$Private,
    [Parameter(ParameterSetName = 'Deploy')][switch]$Attest,
    [Parameter(Mandatory, ParameterSetName = 'Smoke')][switch]$SmokeOnly
)
$ErrorActionPreference = "Stop"
if ($PSCmdlet.ParameterSetName -eq 'Smoke' -and -not $SmokeOnly) { throw 'SmokeOnly must be true; no deployment target was selected.' }
if ($Attest -and -not $Private) { throw '-Attest needs -Private. az acr build cannot write SBOM or provenance attestations.' }
$imageValidation = "import importlib, os; from pathlib import Path; [importlib.import_module(m.stem) for m in sorted(Path('.').glob('*.py'))]; import agent_publisher; assert os.getuid() != 0; assert agent_publisher.runtime_package()[0]; import agent_bundle; assert agent_bundle.agent_package()[0]; assert Path('agents.json').read_text(); assert Path('static/index.html').read_text(); from experiments_api import DEFAULT_DIR, ExperimentReports; assert ExperimentReports(DEFAULT_DIR).reports()"
$workbenchDir = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'image-context.ps1')
$stage = Join-Path ([IO.Path]::GetTempPath()) ("workbench-build-" + [guid]::NewGuid().ToString("N"))
try {
    New-Item -ItemType Directory -Path (Join-Path $stage "frontend") -Force | Out-Null
    foreach ($name in @(Get-ImageContextFile $workbenchDir)) {
        Copy-Item (Join-Path $workbenchDir $name) $stage
    }
    New-Item -ItemType Directory -Path (Join-Path $stage "agent_runtime") | Out-Null
    foreach ($name in @("main.py", "demo_tools.py", "mcp_client.py", "router_context.py", "requirements.txt")) {
        Copy-Item (Join-Path $workbenchDir "agent_runtime/$name") (Join-Path $stage "agent_runtime")
    }
    New-Item -ItemType Directory -Path (Join-Path $stage "basic_agent_source") | Out-Null
    foreach ($name in @("main.py", "requirements.txt", "instructions.md")) {
        Copy-Item (Join-Path $workbenchDir "basic_agent_source/$name") (Join-Path $stage "basic_agent_source")
    }
    New-Item -ItemType Directory -Path (Join-Path $stage "agent_templates/agents") -Force | Out-Null
    Copy-Item (Join-Path $workbenchDir "agent_templates/*.py") (Join-Path $stage "agent_templates")
    Copy-Item (Join-Path $workbenchDir "agent_templates/agents/*.json") (Join-Path $stage "agent_templates/agents")
    New-Item -ItemType Directory -Path (Join-Path $stage "benchmark_core/data") -Force | Out-Null
    Copy-Item (Join-Path $workbenchDir "benchmark_core/*.py") (Join-Path $stage "benchmark_core")
    Copy-Item (Join-Path $workbenchDir "benchmark_core/data/*.json") (Join-Path $stage "benchmark_core/data")
    New-Item -ItemType Directory -Path (Join-Path $stage "experiment_reports") | Out-Null
    Copy-Item (Join-Path $workbenchDir "experiment_reports/*.json") (Join-Path $stage "experiment_reports")
    foreach ($pattern in @("package.json", "package-lock.json", "index.html", "tsconfig*.json", "vite.config.ts")) {
        Copy-Item (Join-Path $workbenchDir "frontend/$pattern") (Join-Path $stage "frontend")
    }
    Copy-Item (Join-Path $workbenchDir "frontend/src") (Join-Path $stage "frontend/src") -Recurse
    if ($SmokeOnly) {
        $image = 'workbench-smoke:local'
        & docker build --pull --platform linux/amd64 --tag $image --file (Join-Path $stage "Dockerfile") $stage
        if ($LASTEXITCODE -ne 0) { throw "Local smoke image build failed" }
        & docker run --rm --network none --platform linux/amd64 --entrypoint python $image -c $imageValidation
        if ($LASTEXITCODE -ne 0) { throw "Smoke image import validation failed" }
        Write-Output 'LOCAL_IMAGE_IMPORT_SMOKE_PASSED=True'
        return
    }
    if ($Private) {
        Get-Command docker -ErrorAction Stop | Out-Null
        if ($Attest) {
            & docker buildx version | Out-Null
            if ($LASTEXITCODE -ne 0) { throw '-Attest needs docker buildx. Podman and the classic docker builder cannot write attestations.' }
        }
        $loginServer = & az acr show --subscription $Subscription --name $Registry --query loginServer --output tsv --only-show-errors
        if ($LASTEXITCODE -ne 0 -or !$loginServer) { throw "Registry lookup failed" }
        $image = "${loginServer}/workbench:$Tag"
        & az acr login --subscription $Subscription --name $Registry --only-show-errors
        if ($LASTEXITCODE -ne 0) { throw "Registry login failed" }
        & docker build --pull --platform linux/amd64 --tag $image --file (Join-Path $stage "Dockerfile") $stage
        if ($LASTEXITCODE -ne 0) { throw "Local image build failed" }
        & docker run --rm --platform linux/amd64 --entrypoint python $image -c $imageValidation
        if ($LASTEXITCODE -ne 0) { throw "Image validation failed" }
        if ($Attest) {
            # BuildKit writes the SBOM and provenance into an image index, so the pushed digest is not the local build's digest.
            & docker buildx build --pull --platform linux/amd64 --sbom=true --provenance=mode=max --tag $image --file (Join-Path $stage "Dockerfile") --push $stage
            if ($LASTEXITCODE -ne 0) { throw "Attested image build and push failed" }
        } else {
            & docker push $image
            if ($LASTEXITCODE -ne 0) { throw "Image push failed" }
        }
        $imageDigest = & az acr repository show --subscription $Subscription --name $Registry --image "workbench:$Tag" --query digest --output tsv --only-show-errors
        if ($LASTEXITCODE -ne 0 -or $imageDigest -notmatch '^sha256:[a-f0-9]{64}$') { throw "Image digest lookup failed" }
        $digest = "${loginServer}/workbench@$imageDigest"
        if ($Attest) {
            & docker pull --platform linux/amd64 $digest
            if ($LASTEXITCODE -ne 0) { throw "Image pull verification failed" }
            & docker run --rm --platform linux/amd64 --entrypoint python $digest -c $imageValidation
            if ($LASTEXITCODE -ne 0) { throw "Pulled image validation failed" }
            $sbom = (& docker buildx imagetools inspect $digest --format '{{ json .SBOM.SPDX }}') -join "`n"
            if ($LASTEXITCODE -ne 0 -or $sbom -notmatch '"SPDXID"\s*:\s*"SPDXRef-DOCUMENT"') { throw "Pushed image has no SBOM attestation" }
            $provenance = (& docker buildx imagetools inspect $digest --format '{{ json .Provenance.SLSA }}') -join "`n"
            if ($LASTEXITCODE -ne 0 -or $provenance -notmatch '"(buildDefinition|buildType)"') { throw "Pushed image has no provenance attestation" }
            Write-Output $digest
            Write-Output 'PRIVATE_BUILD_PUSH_AND_PULL_VERIFIED=True'
            Write-Output 'IMAGE_SBOM_AND_PROVENANCE_VERIFIED=True'
            return
        }
        $localImage = & docker image inspect $image --format '{{json .RepoDigests}} {{.Id}}'
        if ($LASTEXITCODE -ne 0 -or "$localImage" -notmatch '^(\[.*\]|null) (?:sha256:)?([a-f0-9]{64})$') { throw "Pushed image digest does not match the local build" }
        $localId = $Matches[2]
        $parsedDigests = $Matches[1] | ConvertFrom-Json
        if ($parsedDigests -notcontains $digest) {
            # Podman compresses layers on push, so its local manifest digest differs; the config digest still identifies the build.
            $pushedConfig = & az acr manifest show --subscription $Subscription --registry $Registry --name "workbench@$imageDigest" --query config.digest --output tsv --only-show-errors
            if ($LASTEXITCODE -ne 0 -or "$pushedConfig" -ne "sha256:$localId") { throw "Pushed image digest does not match the local build" }
        }
        & docker pull --platform linux/amd64 $digest
        if ($LASTEXITCODE -ne 0) { throw "Image pull verification failed" }
        Write-Output $digest
        Write-Output 'PRIVATE_BUILD_PUSH_AND_PULL_VERIFIED=True'
    } else {
        $publicAccess = & az acr show --subscription $Subscription --name $Registry --query publicNetworkAccess --output tsv --only-show-errors
        if ($LASTEXITCODE -ne 0 -or $publicAccess -ne 'Enabled') { throw "ACR Tasks requires an explicitly public registry; use -Private for private builds" }
        & az acr build --subscription $Subscription --registry $Registry --image "workbench:$Tag" --file (Join-Path $stage "Dockerfile") $stage --no-logs
        if ($LASTEXITCODE -ne 0) { throw "Registry build failed" }
    }
} finally {
    Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
}