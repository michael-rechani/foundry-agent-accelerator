param(
    [string]$TestResultsDirectory = (Join-Path $PSScriptRoot '../../workbench/frontend/test-results'),
    [string[]]$Names = @()
)

$ErrorActionPreference = 'Stop'
$sources = [ordered]@{
    'lab-benchmarks-overview-dark.png' = 'benchmarks-overview-dark.png'
    'lab-chat-start-dark.png' = 'chat-start-dark.png'
    'lab-model-routing-dark.png' = 'model-routing-dark.png'
    'lab-auto-route-dark.png' = 'auto-route-dark.png'
    'lab-live-canvas-dark.png' = 'live-canvas-dark.png'
    'lab-voice-live.png' = 'voice-live.png'
    'lab-voice-live-dark.png' = 'voice-live-dark.png'
    'lab-create-agent-dark.png' = 'create-agent-dark.png'
    'lab-design-loop-test-dark.png' = 'design-loop-test-dark.png'
    'lab-design-loop-revision-dark.png' = 'design-loop-revision-dark.png'
    'lab-design-loop-review-dark.png' = 'design-loop-review-dark.png'
    'lab-architecture-flow-dark.png' = 'architecture-flow-dark.png'
}

foreach ($selected in $Names) {
    if (!$sources.Contains($selected)) { throw "Unknown screenshot: $selected" }
}

# Resolve and validate the selected set before replacing any documentation assets.
$outputs = [ordered]@{}
foreach ($name in $sources.Keys) {
    if ($Names.Count -gt 0 -and $name -notin $Names) { continue }
    $matches = @(Get-ChildItem -LiteralPath $TestResultsDirectory -Recurse -File -Filter $sources[$name] |
        Where-Object { $_.Directory.Name -match '-desktop$' })
    if ($matches.Count -ne 1) {
        throw "Expected one desktop output for $($sources[$name]); found $($matches.Count). Run the full desktop frontend suite first."
    }
    $bytes = [IO.File]::ReadAllBytes($matches[0].FullName)
    if ($bytes.Length -lt 24 -or [Convert]::ToBase64String($bytes, 0, 8) -ne 'iVBORw0KGgo=') {
        throw "Not a PNG: $($matches[0].FullName)"
    }
    $width = ([int]$bytes[16] -shl 24) -bor ([int]$bytes[17] -shl 16) -bor ([int]$bytes[18] -shl 8) -bor $bytes[19]
    $height = ([int]$bytes[20] -shl 24) -bor ([int]$bytes[21] -shl 16) -bor ([int]$bytes[22] -shl 8) -bor $bytes[23]
    if ($width -ne 1440 -or $height -ne 1000) {
        throw "$name is $width x $height; expected uncropped 1440 x 1000 output."
    }
    $outputs[(Join-Path $PSScriptRoot "screenshots/$name")] = $bytes
}
$staging = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
try {
    $staged = @(foreach ($path in $outputs.Keys) {
        $file = Join-Path $staging.FullName (Split-Path -Leaf $path)
        [IO.File]::WriteAllBytes($file, $outputs[$path])
        $file
    })
    & python (Join-Path $PSScriptRoot 'optimize-pngs.py') @staged
    if ($LASTEXITCODE -ne 0) {
        throw 'PNG optimization failed. Install the optimizer with: python -m pip install pyoxipng'
    }
    foreach ($path in $outputs.Keys) {
        Copy-Item -LiteralPath (Join-Path $staging.FullName (Split-Path -Leaf $path)) -Destination $path
        Write-Output "Refreshed $path"
    }
} finally {
    Get-ChildItem -LiteralPath $staging.FullName -File | Remove-Item
    Remove-Item -LiteralPath $staging.FullName
}
