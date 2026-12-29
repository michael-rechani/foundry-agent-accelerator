# Run the next experiments on the private runner

This runbook is for maintainers running approved live experiments on the
private Linux runner. Do not run these from CI or from outside the Foundry
private network. Stage a checkout of the reviewed commit through the
[private runner artifact channel](private-deployment.md). Use example inputs
only. The runs do not publish agents or change network access.

| Work | Scope | `experiments.py plan`: likely / upper estimate | Run caps |
| --- | --- | --- | --- |
| #750 | Five `library-v4` support cases x one repeat x router default and gpt-4.1 pin; `gpt-5-mini` judges both | $0.32 / $0.71, up to 10 judge calls | $0.80 |
| #755 | All five extended-v1 datasets; 245 cases x one repeat x router default; no judge | $4.89 / $10.34 total | $1.50 shared, as approved; stop if remaining cap rejects the next batch |
| #751 / #706 | Five `library-v4` cases x five repeats x six router configs for each of three flagship templates | Support $2.40 / $6.00; finance $2.00 / $5.00; purchasing $2.00 / $5.00 | $7 / $6 / $6 |
| #751 / #707 | Two scratch hosted agents, eight fresh sessions per variant, cold turn plus warm follow-up | $0.37 / $0.91 model-call proxy only; snapshot and hosting charges not included | Not ready; reserve at most $2 for model calls |

Proposed model-call caps total **$23.30**, including the reserved snapshot
allowance. A cap is an estimate-based stop, not an Azure billing limit.
The #755 estimate uses the most expensive default router candidate. The
historical measured rate puts 245 conversations at about $0.48, not a guarantee;
do not increase the shared cap to get past a refusal.

## Private VM setup

The operator needs Run Command write/read/delete permissions on that VM and an
authorized role administrator must grant the VM managed identity temporary
**Foundry User** at **account scope** for #750, or at project scope for
agent-only runs. The role at account scope is inherited by the project. Confirm
the `gpt-5-mini` judge deployment already exists; do not create one as a
fallback. Grant before starting the VM; allow for cached identity tokens.
Revoke the grant when finished. See [Permissions](permissions.md).

The runner can stop before it writes a final report. Plan around each cutoff:

- `runner-idle.timer` deallocates the VM after it has been idle for a while. Stop it
  with `systemctl stop runner-idle.timer` before the first batch, and run
  `systemctl start runner-idle.timer` when the last batch is done. A reboot
  starts it again, so stop it again after any restart.
- A daily auto-shutdown schedule (`terraform/runner/main.tf`, 03:00 UTC by
  default) deallocates the VM whatever it is doing. Start each batch early
  enough to finish before then; a six-config #706 agent takes about two hours.
  Don't disable the schedule; it is the backstop against a forgotten VM.
- In a managed tenant, a governance automation outside this repository can
  deallocate the VM on its own schedule. You can't pause it. Set the experiment
  preflight to the earliest applicable cutoff.

Run one batch per managed Run Command (`az vm run-command create
--async-execution`) and delete it once its output has been read.

### Checkpoint and resume

Live runs commit completion, score metadata, and list-price spend after every
case/repeat to a SQLite checkpoint. With `--output FILE` the default is
`FILE` with its suffix replaced by `.checkpoint.sqlite3`; otherwise it is
`evaluations/results/experiments/<experiment-id>.checkpoint.sqlite3`. Use a
restricted directory on a persistent VM disk (not the temporary disk) and keep
the database and any adjacent SQLite journal together. Do not copy a running
checkpoint, commit it, or put it on a filesystem without reliable file locks.
No prompts, answers, or tool receipts are stored in the checkpoint.

Before the first run, verify the Foundry deployment versions and record a stable
identifier for that inventory with `--model-revision`, including router
configuration and candidate versions and the judge deployment, if used. Verify
the inventory again before resuming; the identifier is an operator attestation,
not a version pin or an Azure lookup. Use explicit deployed-agent versions, not
`latest`. The runner rejects incompatible checkpoints (including changed selected
cases, instructions, configurations, prices, project, or revision identifier)
and refuses to mix model versions if the service reports drift. Where the
service returns only an alias, it cannot detect an update behind that alias.

`--shutdown-utc HH:MM` defaults to `03:00`. The look-ahead uses the remaining work,
upper-bound agent call counts, quota pacing, and the judge polling allowance.
Use `--shutdown-policy refuse` on the private runner to stop before sending
requests when the estimate reaches the next cutoff. The default is `warn`;
`--seconds-per-call` overrides the 30-second agent call estimate before pacing.
This is not a guarantee: retries, long replies, or an earlier governance stop
can still interrupt a run.

After deallocation, confirm the earlier command is no longer running, restart
the VM, stop the idle timer again, and rerun the individual `experiments.py run`
command with the same definition, project, checkpoint path and verified revision,
adding `--resume`. Keep `--max-cost-usd` at the original **total** authorized cap
(not the remainder). Completed cases are not sent again, and their already
recorded charges count against that cap. An existing checkpoint is never silently
replaced. For an intentionally new experiment run, choose a new checkpoint path.
The checkpoint also binds the run to the execution and scoring implementation,
including the route parser, reply classification, and tool receipts. Resume refuses
checkpoints made with different scoring code or before scoring fingerprints were
recorded. The report keeps that fingerprint and the original and compatible
resume checkout revisions.

If shutdown left a case or judge batch in flight, the runner cannot tell whether
Foundry billed it. Resume refuses until you reconcile the **full** charge for
that operation (all requests in the case or batch) and pass
`--interrupted-cost-usd`. Use zero only if you verified there was no charge.
The runner records the amount and does not resend the operation; an interrupted
case is marked as an incomplete infrastructure attempt, not a failed answer.
It counts toward the error limit but is excluded from the pass rate and paired
comparisons. If you cannot reconcile a
charge, leave the run stopped. Finished deterministic checks are recovered even
when their judge batch was interrupted or not yet sent. The report flags those
missing judge scores; it does not regenerate answers to get them. If requesting
`--transcripts` on resume, use a new file: it will contain only that invocation's
answers and cannot recover answers from the checkpoint.

On the runner, prepare `.venv` in the staged checkout using approved package
access: `python3.14 -m venv .venv`, then
`.venv/bin/python -m pip install --require-hashes -c evaluations/requirements.txt -r evaluations/requirements.lock`.
Use a fresh, restricted evidence directory for each invocation. Determine the
approved Foundry private endpoint IPv4 addresses ahead of time.

Save this script as `run-experiment-phase2.sh`. Managed Run Command sets the
named Linux parameters as environment variables.

```bash
#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$FAI_CHECKOUT"
export FOUNDRY_PROJECT_ENDPOINT="$FAI_ENDPOINT" AZURE_TOKEN_CREDENTIALS=ManagedIdentityCredential
out="$FAI_EVIDENCE"
phase="$FAI_PHASE"
mkdir -m 700 "$out"
py=.venv/bin/python
defs=evaluations/experiments/definitions
host=${FOUNDRY_PROJECT_ENDPOINT#https://}
addresses=$(getent ahostsv4 "${host%%/*}" | awk '{print $1}' | sort -u)
for ip in $addresses; do
    case ",$FAI_PRIVATE_IPV4," in
        *",$ip,"*) ;;
        *) echo "Unexpected DNS address for the Foundry private endpoint" >&2; exit 2 ;;
    esac
done
test -n "$addresses"

run() {
    local definition="$1" cap="$2" key="$3"
    "$py" evaluations/experiments.py plan "$definition" | tee "$out/$key.plan.log"
    "$py" evaluations/experiments.py run "$definition" --live --require-priced \
        --model-revision "$FAI_MODEL_REVISION" --shutdown-policy refuse \
        --max-cost-usd "$cap" --output "$out/$key.json" | tee "$out/$key.run.log"
    "$py" evaluations/experiment_report.py check "$out/$key.json"
}

case "$phase" in
    judge)
        run "$defs/live-support-judge-smoke.json" 0.80 judge
        ;;
    extended)
        remaining=1.50
        for agent in purchasing support finance document-intake auto-route; do
            run "$defs/$agent-extended-v1-router-default.json" "$remaining" "$agent"
            remaining=$("$py" -c '
import re, sys
from decimal import Decimal
from pathlib import Path
spent, = re.findall(r"\(about \$([0-9.]+) spent at list prices\)\.$",
                    Path(sys.argv[2]).read_text(), re.M)
remaining = Decimal(sys.argv[1]) - Decimal(spent) - Decimal("0.01")
if remaining <= 0:
    raise SystemExit("Extended dataset budget exhausted")
print(remaining)
' "$remaining" "$out/$agent.run.log")
        done
        ;;
    router)
        for agent in customer-support-escalation finance-contract-control purchasing-order-assistant; do
            cap=6
            if [ "$agent" = customer-support-escalation ]; then cap=7; fi
            "$py" - "$agent" > "$out/$agent.definition.json" <<'PYTHON'
import json, sys
agent = sys.argv[1]
pins = ("gpt-4.1", "gpt-5.1", "gpt-4.1-mini", "gpt-5.4-mini", "gpt-5.4-nano")
configs = [{"id": "router-default", "model": "model-router"}]
configs += [{"id": "pin-" + name.replace(".", "-"), "model": "model-router",
             "router": {"profile": "pin:" + name}} for name in pins]
print(json.dumps({"experiment_id": "router-pin-706-" + agent, "agent": agent,
                  "dataset": {"id": "library-v4"}, "baseline_config_id": "router-default",
                  "repeats": 5, "configs": configs,
                  "thresholds": {"max_pass_rate_drop": 0, "max_cost_increase_pct": None}}, indent=2))
PYTHON
            run "$out/$agent.definition.json" "$cap" "$agent"
        done
        ;;
    *) echo "Expected judge, extended or router" >&2; exit 2 ;;
esac
```

From an authorized operator's shell, confirm the private account and grant access
once for the series. Verify the endpoint belongs to that account and resolves
through private DNS on the VM.

```powershell
$network = az resource show --ids $foundryAccountId --query properties.publicNetworkAccess -o tsv
if ($LASTEXITCODE -ne 0 -or $network -ne 'Disabled') { throw 'Foundry is not verified private' }
# For an authorized RBAC operator after verifying there is no equivalent grant.
# Use the project ARM ID instead for agent-only runs.
$grantId = az role assignment create --assignee-object-id $runnerPrincipalId `
  --assignee-principal-type ServicePrincipal --role 'Foundry User' --scope $foundryAccountId --query id -o tsv
if ($LASTEXITCODE -ne 0 -or -not $grantId) { throw 'Temporary role was not granted' }
```

Run the phases in order, using a new command name and evidence directory each
time. Do not retry an uncertain execution.

```powershell
$phase = 'judge' # then 'extended', then 'router'; review each result first
$name = "experiments-$phase"
az vm run-command create --subscription $subscription --resource-group $runnerGroup `
  --vm-name $runnerVm --name $name --async-execution true --timeout-in-seconds 14400 `
  --script (Get-Content -Raw .\run-experiment-phase2.sh) `
  --parameters "FAI_CHECKOUT=$privateCheckout" "FAI_ENDPOINT=$projectEndpoint" `
  "FAI_EVIDENCE=$evidenceDirectory" "FAI_PHASE=$phase" "FAI_PRIVATE_IPV4=$approvedPrivateIpv4" `
  "FAI_MODEL_REVISION=$verifiedModelRevision"
az vm run-command show --subscription $subscription --resource-group $runnerGroup `
  --vm-name $runnerVm --name $name --expand instanceView --query instanceView
```

Set `$approvedPrivateIpv4` to the comma-separated verified addresses. Wait for
`Succeeded` and exit code `0` before taking reports via the private artifact
channel. Once done, delete the Run Command resource (`az vm run-command delete`
with the same subscription, group, VM, and name), and revoke only the grant
created above (`az role assignment delete --ids $grantId`).

## Evidence and snapshot follow-up

- **#750:** Confirm both configs have a 1–5 score, look at coverage, and record
  the judge spend. A service-side judge error is not a quality regression.
- **#755:** Save reports including each failure reason. Classify failures as an
  agent problem, case problem, or possible run-to-run noise; keep content-filter
  blocks separate. Auto-Route measures triage, not specialist answers, and
  applies `forbidden_patterns` to clarification replies. Tool-result injection
  still uses pasted simulated blocks, not actual tool responses. Keep v1 and
  the purchasing vendor-override guards unchanged; fix case data only in v2.
- **#706:** No scratch agents. Confirm the five pins are still supported; do
  not silently substitute models. Preserve each report's `case_measurements`
  with `failed_cases` (join on case and repeat), and the definition. Rebuild
  pooled rates and percentiles from the rows, not from the three medians.
  This repeat matrix is balanced; the original #706 sample was not.
- **#707:** Requires scratch agents; `experiments.py run` cannot publish them
  or measure streaming startup and warm-session deltas. Do not use the flagship
  publisher against the canonical names. Before any publish, qualify two
  disposable support copies on the same private project, with the same source,
  model and idle timeout, differing only in the snapshot bit. Review a streaming
  probe that alternates variants, preserves each session for its second turn,
  records per-session cold/warm duration and first reply/output/tool events, and
  stops on unknown spend. Review a teardown that deletes only those two names on
  both success and failure and verifies they are gone. Resolve hosting and
  snapshot pricing before committing to the cap. Until then, this step is
  blocked; do not publish or remove the original report's caveat.
