param(
    [Parameter(Mandatory)][string]$BaseUrl,
    [string]$PythonCommand = 'python',
    [switch]$SkipAgentCall,
    # For a Lab with Microsoft Entra sign-in: check /healthz and that the API requires sign-in, nothing more.
    [switch]$SignedOut
)
$ErrorActionPreference = 'Stop'
$resolvedPython = $PythonCommand
if (-not $PSBoundParameters.ContainsKey('PythonCommand') -and
    -not (Get-Command $resolvedPython -ErrorAction SilentlyContinue) -and
    (Get-Command 'python3' -ErrorAction SilentlyContinue)) {
    $resolvedPython = 'python3'
}
$workbenchDir = Split-Path -Parent $PSScriptRoot
$arguments = @((Join-Path $workbenchDir 'verify_private.py'), '--base-url', $BaseUrl)
if ($SignedOut) { $arguments += '--signed-out' }
else {
    $arguments += '--check-storage'
    if (-not $SkipAgentCall) { $arguments += '--run-agent' }
}
& $resolvedPython @arguments
if ($LASTEXITCODE -ne 0) { throw 'Private Lab verification failed; inspect the reported check before retrying.' }
