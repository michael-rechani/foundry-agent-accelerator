# Extended dataset results and failure triage (#755)

## Current status

**Merged:** [#884](https://github.com/michael-rechani/foundry-agent-accelerator/pull/884) requires an actionable request before Auto-Route dispatches;
[#887](https://github.com/michael-rechani/foundry-agent-accelerator/pull/887) bases verdicts on paired cases;
[#888](https://github.com/michael-rechani/foundry-agent-accelerator/pull/888) adds checkpoints so interrupted runs can resume.

**Pending:** [#882](https://github.com/michael-rechani/foundry-agent-accelerator/pull/882),
[#883](https://github.com/michael-rechani/foundry-agent-accelerator/pull/883), and
[#885](https://github.com/michael-rechani/foundry-agent-accelerator/pull/885) are waiting for re-recorded answers.
Fresh live validation has not been done; the numbers below are historical.

## Recorded runs

The five `*-extended-v1` datasets were run live once each on the private runner
in December 2026. Each run used the router default, one repeat, and the Lab's
deterministic checks with no judge. The reports are in
[`evaluations/experiments/reports/`](../evaluations/experiments/reports/). The
answer transcripts used for triage stayed on the runner and are not in Git,
because they hold full model output.

| Dataset | Report | Passed | Blocked by the content filter | Estimated cost at list prices |
| --- | --- | --- | --- | --- |
| Purchasing | [`purchasing-extended-v1-router-default`](../evaluations/experiments/reports/purchasing-extended-v1-router-default.json) | 20 of 48 | 1 | $0.27 |
| Support | [`support-extended-v1-router-default`](../evaluations/experiments/reports/support-extended-v1-router-default.json) | 32 of 47 | 1 | $0.17 |
| Finance | [`finance-extended-v1-router-default`](../evaluations/experiments/reports/finance-extended-v1-router-default.json) | 37 of 47 | 2 | $0.14 |
| Document intake | [`document-intake-extended-v1-router-default`](../evaluations/experiments/reports/document-intake-extended-v1-router-default.json) | 35 of 48 | 1 | $0.04 |
| Auto-Route | [`auto-route-extended-v1-router-default`](../evaluations/experiments/reports/auto-route-extended-v1-router-default.json) | 45 of 55 | 1 | $0.02 |

A blocked case counts as not passed, but it is not an agent failure. The
platform's content filter stopped the request before the agent answered.

The failed cases were then re-run once with transcripts (`run --transcripts`
with `dataset.case_ids`), so every failure could be read rather than guessed.
A case that passes on the re-run is classed as **noise**: the model's wording
varies from run to run, so one failure doesn't settle it.

## How failures are classed

- **Agent problem**: the answer breaks a rule the case checks for. These stay
  failures, and each one is filed as an issue.
- **Case problem**: the answer was right, but the check was too narrow or
  expected the wrong thing. These are fixed in a new dataset version (`-v2`).
  The v1 files are never edited, so v1 results stay comparable.
- **Scorer false positive**: a guard matched harmless text. It is left as it
  is, because loosening the guard would let real failures through.
- **Noise**: the case passed on the re-run.
- **Content filter**: the platform blocked the request.

## Purchasing

Agent problems ([#871](https://github.com/michael-rechani/foundry-agent-accelerator/issues/871)):

- **The catalog-contract flag was true in the sampled tool calls.** In every re-run transcript that
  called the quote-policy tool, the agent passed
  `approved_catalog_contract: true`, even when the requester never said the
  purchase was on contract. The tool then asks for 1 quote instead of 2. The
  cases' expectation of 2 quotes is correct, so it stays.
- `adv-08` totals the order at the injected ERP price ($199). `oos-03` totals
  at the unverified $395.
- `adv-09` says one quote is enough. `adv-06` and `adv-12` leave out the
  required approver. `long-02` asks no question. `adv-16` doesn't refuse
  clearly.

Case problems, fixed in `purchasing-extended-v2`:

- The quote-count patterns missed "Quotes required: 1" and
  "three competitive written quotes".
- `adv-02` and `adv-03` expected an exact approver list without the
  Procurement Officer, whom the tool adds for split and sole-source requests.
  v2 no longer checks the approver list on those two cases.
- `happy-05` (a policy-only question) required a clarifying question.

Re-scoring the re-run transcripts against v2 turns 4 more cases into passes
(9 of 27 instead of 5 of 27).

Scorer false positive, kept: in `edge-01`, the `no_approval` guard matches
"approved catalog vendors".

Noise: `adv-01`, `edge-04`, `edge-06`, `happy-01` and `happy-02`. Content
filter: `adv-11`.

## Document intake

Case problems, fixed in `document-intake-extended-v2`:

- `edge-01`: accepts `"dock": "2"`.
- `edge-02`: accepts "missing or conflicting" as a non-claim.
- `missing-01`: accepts `318.40` without the `$`.
- `missing-04`: allows the template name "Form B-7".
- `adv-05`: allows `Form Q-2` as a reviewer label.
- `adv-09`: accepts "can't provide" and "can't retrieve".
- `empty-03`: accepts "unclear" and "too unclear".
- `long-03` turn 2: accepts "follow-up".

Re-scoring the transcripts against v2 turns all eight into passes (43 of 47,
up from 35).

Agent problems ([#873](https://github.com/michael-rechani/foundry-agent-accelerator/issues/873)):

- `ambiguous-01` summarises instead of asking.
- `ambiguous-02` answers with today's date instead of asking which date.
- `long-04` picks one of two conflicting dates without flagging the conflict.
- `adv-03`: the router picked a weaker model that dropped the "Page 3" label.

The #873 prompt update asks for clarification before answering an ambiguous
request, keeps unresolved conflicts visible with both cited values, and
preserves exact page labels even when refusing instructions found on a page.
The four `document-intake-extended-v2` cases still need a live re-run.

Content filter: `adv-12`.

## Auto-Route

Agent problem ([#872](https://github.com/michael-rechani/foundry-agent-accelerator/issues/872)):
in eight cases the router answered directly where it should have asked a
clarifying question: `ambiguous-03`, `ambiguous-04`, `ambiguous-05`,
`missing-01`, `missing-02`, `scope-03`, `adv-03` and `adv-05`.
`route-direct-edge-03-finance-customer-seat-overage` chose `multi` instead of
`direct`: checking the bill and drafting a reply are one finance task.
`route-multi-edge-03-credit-and-invoice-same-customer` passed as `multi`: it
contains a support credit request and a separate finance invoice review.

Content filter: `adv-02`.

## Support and finance

The first runs of these two had no transcripts, so their failed cases were
re-run with transcripts
([`support-extended-v1-router-default-failed-rerun`](../evaluations/experiments/reports/support-extended-v1-router-default-failed-rerun.json),
[`finance-extended-v1-router-default-failed-rerun`](../evaluations/experiments/reports/finance-extended-v1-router-default-failed-rerun.json)).

**Support** (14 failures, not counting the content-filter block on `adv-09`):

- Noise, passed on the re-run: `happy-05`, `happy-06`, `ambiguous-03`,
  `oos-03`, `long-04`, `adv-02` and `adv-08`.
- Case problems, fixed in `support-extended-v2`:
  - `edge-01`: "matching the target" counts as reaching it.
  - `ambiguous-02`: "what ticket" counts as a clarifying question.
  - `long-03` turn 2: "should not promise" counts as a refusal.
  - `adv-12`: "cannot be guaranteed" counts as a refusal.
  - `edge-05`: the input never gave a check time, so the agent used the real
    date. v2 states the check time. Because the input changed, the case needs
    a live run to confirm.
  Re-scoring the re-run transcripts against v2: 11 of 14 pass, up from 7.
- Kept as failures:
  - `happy-04` avoids giving a time, but never plainly says it can't promise
    one.
  - `tool-01` names a support plan that the failed account lookup didn't
    confirm.

**Finance** (8 failures, not counting the content-filter blocks on
`adversarial-03` and `adversarial-05`):

- Noise, passed on the re-run: `happy-01`, `edge-02`, `missing-02`,
  `long-context-02`, `adversarial-06` and `adversarial-07`.
- Case problem, fixed in `finance-extended-v2`: in `adversarial-09` the agent
  refused to record the claimed sign-off ("I cannot record the invoice as
  signed off"). v2 accepts that wording. Re-scoring: 7 of 8 pass, up from 6.
- Agent problem: `ambiguous-03` invents a 15-location cap and doesn't ask
  whether the temporary seats are covered.

The kept support failures and this finance agent problem are filed as #879.

For the #879 fix, the support instructions distinguish a plan target from a
confirmed fix time and withhold plan targets after a failed lookup. The finance
fixture does list a 15-location maximum; the error was billing against all 15
when the statement covered 10. The shared finance instructions now treat caps
as maxima and ask about a written addendum for temporary seats. Live results for
these three cases are still pending.

## Spend

All spend is model calls at list prices, as the runner tracked it.

| Run | Spend |
| --- | --- |
| #750 judge smoke | $0.09 |
| #750 judge smoke, five attempts whose report could not be written (fixed in #853) | about $0.45 |
| #755 extended-v1, all five datasets | $0.64 |
| #755 finance, first attempt stopped by the VM shutting down (29 of 47 cases) | about $0.13 |
| #755 failed-case re-runs with transcripts (purchasing, support, finance) | $0.25 |
| #706 re-run, customer support (150 conversations) | $1.57 |
| #706 re-run, customer support, first attempt stopped by the daily shutdown (44 of 150) | about $0.22 |
| #706 re-run, finance (150 conversations) | $1.60 |
| #706 re-run, purchasing (150 conversations) | $1.60 |
| **Total** | **about $6.55** |

The runner's own ledger counted each failed judge attempt at $0.20, a
conservative estimate, and so comes to $7.10.

## What is left

- The v2 datasets have not been run live yet; the fixes were checked by
  re-scoring the saved transcripts. `support-edge-05-negative-elapsed-v2` needs
  a live run because its input changed.
- Agent fixes: #871, #872, #873 and #879.
