<#
Measures how fast the Lab answers. Run it from the jumpbox (or any machine that can reach the Lab address).

It sends the four demo prompts (and the Auto-route agent) to /api/reviews the same way the Lab page does, reads the
streamed reply, and prints one table with:

  First tool   seconds until the agent started its first tool call (blank if it called none)
  First text   seconds until the first words of the reply appeared
  Total        seconds until the reply was complete
  Tokens       total tokens the model reported (blank if it did not report them)
  Triage       Auto-route only: seconds spent choosing the specialist
  Specialist   Auto-route only: seconds the chosen specialist took

Every turn is a real model call and costs a small amount (cents). The default is five agents, one run, one turn.

-Turns 2 asks the same question a second time on the same chat thread. The Lab reuses the agent's session for a
thread, so turn 2 shows the warm-session time next to the cold-start time of turn 1.

Examples (the Lab address is the container app's FQDN, a host name or a full https:// URL both work):

  ./measure-lab-speed.ps1 -Fqdn foundry-workbench.example.westus3.azurecontainerapps.io
  ./measure-lab-speed.ps1 -Fqdn <fqdn> -Agents document-intake,auto -Runs 3 -Turns 2

From a laptop, send it to the jumpbox; see "Check Lab speed from the jumpbox" in docs/lab-diagnostics.md.
The script only reads and prompts; it never changes the Lab. Keep a run under about 4 minutes: each turn takes
5 to 30 seconds, so 5 agents x 2 turns is about 3 minutes.

Written for Windows PowerShell 5.1 (what the jumpbox run-command uses) and PowerShell 7.
Run-command passes parameters as text, so there are no switches: use -Turns 2 for the second-turn mode.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][Alias('BaseUrl')][string]$Fqdn,
    # Comma-separated agent IDs. Empty means all five.
    [string]$Agents = '',
    [ValidateRange(1, 10)][int]$Runs = 1,
    # 1 = one question per run. 2 = ask again on the same thread to see warm-session timing.
    [ValidateRange(1, 2)][int]$Turns = 1
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Net.Http
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$base = if ($Fqdn -match '^https?://') { $Fqdn.TrimEnd('/') } else { "https://$($Fqdn.Trim().TrimEnd('/'))" }
$invariant = [Globalization.CultureInfo]::InvariantCulture

# The same prompts as docs/demo-inputs/*.txt, with plain ASCII punctuation so they survive run-command.
$prompts = [ordered]@{}
$prompts['document-intake'] = @'
Answer these questions from the two policy excerpts below, cite the exact section for every point, and flag anything missing or conflicting:
1. How many days do employees have to submit travel expense receipts?
2. Is a manager's pre-approval required for a $650 conference trip?
3. What is the daily meal allowance for out-of-state travel?

Employee Handbook Section 4.2 (2026): Submit itemized travel receipts within 15 business days of returning. Any trip over $500 requires written manager approval before booking.
Finance Travel Memo TM-2027-03 (March 2027): Effective April 2027, itemized receipts must be submitted within 10 business days of trip completion. Pre-approval rules remain unchanged. No meal allowance rate is listed in this memo.
'@
$prompts['customer-support-escalation'] = @'
Northwind Logistics sent an urgent email about ticket #8841. Can you check their support plan and credit rules, calculate how long the issue has been open, flag what engineering still needs to confirm, and draft a calm reply?

Customer email (Priya Nair, VP of Operations, Northwind Logistics):
"Our nightly order export (EXP-902) has been stuck since 2027-05-14 02:00 UTC. We need an immediate $750 credit and a guaranteed fix by 17:00 UTC today. Our annual renewal is coming up next quarter and this outage puts that at risk."

Support desk note (checked at 2027-05-14 09:30 UTC):
Our monitoring alert fired and ticket #8841 opened at 2027-05-14 03:30 UTC.

On-call note:
Engineering hasn't checked the EXP-902 logs yet, and the engineering lead hasn't confirmed whether this is a critical (SEV-1) or major (SEV-2) outage.
'@
$prompts['finance-contract-control'] = @'
Riverside Community Center emailed questioning monthly statement #STMT-4418 before paying. Can you check it against their signed billing agreement and our approval rules, break down every overcharge or math error without counting anything twice, flag any changed terms, tell us who needs to sign off, and draft a calm reply to the customer?

Customer email (Jordan Patel, Operations Director, Riverside Community Center):
"Statement #STMT-4418 looks way higher than our annual agreement. We're seeing $1,500/month instead of $1,200/month for our facility platform, a $250 express processing fee we never agreed to, and terms changed from Net 30 to Net 15. Can you waive the overage and adjust our bill today?"

Statement #STMT-4418 - Riverside Community Center (ACCT-BILL-501)
- Municipal Facility Platform Subscription: 3 months x $1,500.00 = $4,500.00
- Community Portal Support Hours: 10 hours x $140.00 = $1,400.00
- Express Processing Fee: 1 x $250.00 = $250.00
Printed statement total: $6,400.00
Printed terms: Payment due in 15 days (Net 15). Automatically renews for 12 months unless canceled 60 days ahead.
'@
$prompts['purchasing-order-assistant'] = @'
We need to order 45 Ergonomic Office Chairs for our Facilities & Operations team under our $8,500 Q2 budget. Can you check the catalog price, bulk discount, shipping, and purchasing rules, and draft a purchase request?

Request note (Alex Rivera, Facilities Coordinator):
We only have 1 quote so far from Civic & Office Supply Co., and we haven't confirmed our tax-exempt certificate or local sales tax rate yet. Since 45 chairs might go over $10,000, can we just split this into two separate orders of 20 and 25 chairs to skip the 3-quote bid rule?
'@
# Auto-route reuses the purchasing prompt so its triage and specialist times compare with the direct call.
$prompts['auto'] = $prompts['purchasing-order-assistant']

$selected = if ($Agents.Trim()) { @($Agents -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ }) } else { @($prompts.Keys) }
$unknown = @($selected | Where-Object { -not $prompts.Contains($_) })
if ($unknown) { throw "Unknown agent(s): $($unknown -join ', '). Choose from: $($prompts.Keys -join ', ')" }

function Read-Json([string]$Text) {
    try { return $Text | ConvertFrom-Json } catch { return $null }
}

function Invoke-LabTurn {
    param($Client, [string]$AgentId, [string]$Text, [string]$Thread)
    $result = [ordered]@{ FirstTool = $null; FirstText = $null; Total = $null; Tokens = $null; Triage = $null; Specialist = $null; Note = '' }
    $body = @{ agent_id = $AgentId; input = $Text; thread = $Thread } | ConvertTo-Json -Compress
    $request = New-Object System.Net.Http.HttpRequestMessage([System.Net.Http.HttpMethod]::Post, "$base/api/reviews")
    $request.Headers.TryAddWithoutValidation('Accept', 'text/event-stream') | Out-Null
    $request.Headers.TryAddWithoutValidation('X-Workbench-Request', '1') | Out-Null
    $request.Headers.TryAddWithoutValidation('Origin', $base) | Out-Null
    $request.Content = New-Object System.Net.Http.StringContent($body, [Text.Encoding]::UTF8, 'application/json')
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $done = $null
    $failure = $null
    try {
        $response = $Client.SendAsync($request, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead).Result
        if (-not $response.IsSuccessStatusCode) {
            $text = $response.Content.ReadAsStringAsync().Result
            $failure = "HTTP $([int]$response.StatusCode) $($text.Substring(0, [Math]::Min(100, $text.Length)))"
        } else {
            $reader = New-Object IO.StreamReader($response.Content.ReadAsStreamAsync().Result)
            $event = ''
            while (-not $reader.EndOfStream) {
                $line = $reader.ReadLine()
                $at = $watch.Elapsed.TotalSeconds
                if ($line.StartsWith('event:')) { $event = $line.Substring(6).Trim(); continue }
                if (-not $line.StartsWith('data:')) { continue }
                $data = $line.Substring(5).Trim()
                if ($event -eq 'delta') {
                    if ($null -eq $result.FirstText) { $result.FirstText = $at }
                } elseif ($event -eq 'status') {
                    if ($null -eq $result.FirstTool -and (Read-Json $data).stage -eq 'tool') { $result.FirstTool = $at }
                } elseif ($event -eq 'done') {
                    $done = Read-Json $data
                } elseif ($event -eq 'error') {
                    $problem = Read-Json $data
                    $failure = "error $($problem.error)"
                }
            }
        }
    } catch {
        $failure = "exception $($_.Exception.GetBaseException().Message)"
    }
    $result.Total = $watch.Elapsed.TotalSeconds
    if ($null -ne $done) {
        if ($done.usage -and $null -ne $done.usage.total_tokens) { $result.Tokens = [int]$done.usage.total_tokens }
        if ($done.timings) {
            if ($null -ne $done.timings.triage_ms) { $result.Triage = $done.timings.triage_ms / 1000 }
            if ($null -ne $done.timings.specialist_ms) { $result.Specialist = $done.timings.specialist_ms / 1000 }
        }
        if ($done.routing) { $result.Note = "routed to $($done.routing.target_agent_id)" }
    } elseif (-not $failure) {
        $failure = 'no reply'
    }
    if ($failure) { $result.Note = $failure; $result.Total = $null }
    return [pscustomobject]$result
}

function Format-Seconds($Value) {
    if ($null -eq $Value) { return '-' }
    return ([math]::Round([double]$Value, 1)).ToString('0.0', $invariant)
}

function Get-Median([double[]]$Values) {
    if (-not $Values -or $Values.Count -eq 0) { return $null }
    $sorted = @($Values | Sort-Object)
    $middle = [int][math]::Floor($sorted.Count / 2)
    if ($sorted.Count % 2) { return $sorted[$middle] }
    return ($sorted[$middle - 1] + $sorted[$middle]) / 2
}

$client = New-Object System.Net.Http.HttpClient
$client.Timeout = [TimeSpan]::FromSeconds(200)
$rows = @()
"Lab: $base"
"Agents: $($selected -join ', ')  Runs: $Runs  Turns: $Turns  Model calls: $($selected.Count * $Runs * $Turns)"
try {
    foreach ($agentId in $selected) {
        for ($run = 1; $run -le $Runs; $run++) {
            # One thread per run: turn 2 reuses it, and a new run starts cold again.
            $thread = [guid]::NewGuid().ToString()
            for ($turn = 1; $turn -le $Turns; $turn++) {
                $measured = Invoke-LabTurn -Client $client -AgentId $agentId -Text $prompts[$agentId] -Thread $thread
                $rows += [pscustomobject]@{
                    Agent = $agentId; Run = $run; Turn = $turn
                    'First tool (s)' = Format-Seconds $measured.FirstTool
                    'First text (s)' = Format-Seconds $measured.FirstText
                    'Total (s)' = Format-Seconds $measured.Total
                    Tokens = if ($null -ne $measured.Tokens) { $measured.Tokens } else { '-' }
                    'Triage (s)' = Format-Seconds $measured.Triage
                    'Specialist (s)' = Format-Seconds $measured.Specialist
                    Note = $measured.Note
                    Seconds = $measured.Total
                }
                $last = $rows[-1]
                $outcome = if ($null -ne $last.Seconds) { "total $($last.'Total (s)') s" } else { 'failed' }
                "  $agentId run $run turn ${turn}: $outcome $($last.Note)".TrimEnd()
            }
        }
    }
} finally {
    $client.Dispose()
}

''
($rows | Format-Table Agent, Run, Turn, 'First tool (s)', 'First text (s)', 'Total (s)', Tokens, 'Triage (s)', 'Specialist (s)', Note -AutoSize | Out-String -Width 220).TrimEnd()

if ($Runs -gt 1) {
    ''
    'Median over the runs that finished:'
    $summary = $rows | Group-Object Agent, Turn | ForEach-Object {
        $good = @($_.Group | Where-Object { $null -ne $_.Seconds })
        [pscustomobject]@{
            Agent = $_.Group[0].Agent; Turn = $_.Group[0].Turn
            Finished = "$($good.Count)/$($_.Count)"
            'Median total (s)' = Format-Seconds (Get-Median ([double[]]@($good | ForEach-Object { $_.Seconds })))
        }
    }
    ($summary | Format-Table -AutoSize | Out-String -Width 220).TrimEnd()
}
