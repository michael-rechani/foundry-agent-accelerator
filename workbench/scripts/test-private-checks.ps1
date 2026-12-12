$ErrorActionPreference = 'Stop'
$workbenchDir = Split-Path -Parent $PSScriptRoot
$expectedVerifier = (Resolve-Path (Join-Path $workbenchDir 'verify_private.py')).Path
$targetScript = Join-Path $PSScriptRoot 'test-private.ps1'
$origin = 'https://lab.example.invalid'
$fixture = @{
    ExitCode = 0
    Calls = [System.Collections.Generic.List[object]]::new()
}

function fake-python {
    $fixture.Calls.Add(@($args))
    $global:LASTEXITCODE = $fixture.ExitCode
}

function Expect-Failure($Action, $Message) {
    try { & $Action | Out-Null } catch {
        if ($_.Exception.Message -notlike "*$Message*") { throw }
        return
    }
    throw "Expected failure: $Message"
}

$parameters = (Get-Command $targetScript).Parameters
if (-not @($parameters['BaseUrl'].Attributes | Where-Object { $_ -is [System.Management.Automation.ParameterAttribute] -and $_.Mandatory }).Count) {
    throw 'BaseUrl must be mandatory on test-private.ps1.'
}

& $targetScript -BaseUrl $origin -PythonCommand 'fake-python'
if ($fixture.Calls.Count -ne 1) { throw 'Default private check did not invoke the verifier once.' }
$call = $fixture.Calls[0]
if ((Resolve-Path $call[0]).Path -ne $expectedVerifier) { throw "Unexpected verifier path: $($call[0])" }
$expectedArgs = @('--base-url', $origin, '--check-storage', '--run-agent')
if ((@($call | Select-Object -Skip 1) -join '|') -ne ($expectedArgs -join '|')) {
    throw "Unexpected default verifier arguments: $(@($call | Select-Object -Skip 1) -join ' ')"
}

$fixture.Calls.Clear()
& $targetScript -BaseUrl $origin -PythonCommand 'fake-python' -SkipAgentCall
if ($fixture.Calls.Count -ne 1) { throw 'SkipAgentCall private check did not invoke the verifier once.' }
$call = $fixture.Calls[0]
$expectedSkipArgs = @('--base-url', $origin, '--check-storage')
if ((@($call | Select-Object -Skip 1) -join '|') -ne ($expectedSkipArgs -join '|')) {
    throw "Unexpected SkipAgentCall verifier arguments: $(@($call | Select-Object -Skip 1) -join ' ')"
}

$fixture.ExitCode = 1
Expect-Failure { & $targetScript -BaseUrl $origin -PythonCommand 'fake-python' } 'Private Lab verification failed'
$global:LASTEXITCODE = 0
Write-Output 'Private Lab verification wrapper contracts passed: mandatory BaseUrl, verify_private.py resolution, argument forwarding, and failure propagation.'
