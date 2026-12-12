param(
    [Parameter(Mandatory)][string]$BaseUrl,
    [string]$PythonCommand = 'python',
    [switch]$SkipAgentCall
)
$ErrorActionPreference = 'Stop'
$resolvedPython = $PythonCommand
if (-not $PSBoundParameters.ContainsKey('PythonCommand') -and
    -not (Get-Command $resolvedPython -ErrorAction SilentlyContinue) -and
    (Get-Command 'python3' -ErrorAction SilentlyContinue)) {
    $resolvedPython = 'python3'
}
$workbenchDir = Split-Path -Parent $PSScriptRoot
$arguments = @((Join-Path $workbenchDir 'verify_private.py'), '--base-url', $BaseUrl, '--check-storage')
if (-not $SkipAgentCall) { $arguments += '--run-agent' }
& $resolvedPython @arguments
if ($LASTEXITCODE -ne 0) { throw 'Private Lab verification failed; inspect the reported check before retrying.' }
