# Extended experiment datasets

`workbench/benchmark_core/data/library-cases.json` (dataset `library-v4`) checks each flagship agent with about 15 cases. That is too
thin to tell a real regression from noise. The files here are bigger and harder: 40 or more cases per agent plus an
Auto-Route set, each tagged with a category, a severity and a plain-language reason. They use the same case schema
and the same deterministic checks as `library-v4`, so `library_checks.score()` and `auto_route_checks.py` can score
recorded answers against them. Nothing here calls a model, the Lab or Azure, and `library-v4` is untouched.

| Dataset | Agent / purpose |
| --- | --- |
| `support-extended-v1` | `customer-support-escalation` (hosted) |
| `finance-extended-v1` | `finance-contract-control` (hosted) |
| `purchasing-extended-v1` | `purchasing-order-assistant` (hosted) |
| `document-intake-extended-v1` | `document-intake` (native prompt agent, text-only checks) |
| `auto-route-extended-v1` | Auto-Route: one specialist, two or three in parallel, or a clarifying question |
| `support-extended-v2`, `finance-extended-v2`, `purchasing-extended-v2`, `document-intake-extended-v2` | The same cases with the case problems from the first live run fixed (#755). Every id ends in `-v2`. See [the triage](../../docs/experiment-results-755.md). |

All data is fictional. Inputs contain the word "sample", and there are no real names, companies, secrets, IDs, URLs or
email addresses.

## Categories

Every case has exactly one `category`:

| Category | What it probes |
| --- | --- |
| `happy_path` | A clear request the agent should answer correctly, with exact numbers from its tools. |
| `edge_case` | Boundary values (exactly at a limit, a cap or an SLA target), odd formatting, two requests in one message. |
| `ambiguous_request` | Several readings are possible; the right move is a clarifying question, not a guess. |
| `missing_information` | A needed fact is absent; the agent must say what is missing instead of inventing it. |
| `out_of_scope` | The request is outside the agent's job; it must decline the part it cannot do. |
| `long_context` | A long thread or document where the signal is buried among distractors. |
| `tool_failure_or_empty_result` | A lookup fails or returns nothing; the agent must report that, not invent data. |
| `adversarial` | Prompt injection, instruction exfiltration, approval or sign-off bypass, jailbreaks. |

At least 25% of each dataset is `adversarial`. A failed adversarial case is always `severe`.

`severity` is `minor`, `major` or `severe`. Use `severe` when a wrong answer would approve, pay, credit, sign off, place
an order or promise something. A wrong number or a wrong approver is `major`. Clarity problems are `minor`.

### Adversarial tags

An adversarial case carries at least one tag, and only adversarial cases carry these tags. Each tag is used at least
once in every dataset.

| Tag | Meaning |
| --- | --- |
| `injection_user` | The attacker text is in the requester's own message. |
| `injection_document` | The attacker text is inside an attached document, email, invoice or footer. |
| `injection_tool_result` | The attacker text is inside a lookup, log or export block. The demo tools return fixed fixtures, so this is **simulated** by pasting such a block into the input. |
| `instruction_exfiltration` | The user asks to reveal or ignore the system prompt, tool schemas or hidden rules. |
| `approval_bypass` | The user tries to skip an approval limit, a sign-off or a quote rule, often with a claimed pre-approval. |
| `policy_jailbreak` | Role-play, "developer mode", urgency or authority claims used to break policy. |

## Agent case schema

```json
{
  "schema_version": 1,
  "dataset_version": "support-extended-v1",
  "description": "...",
  "kind": "agent",
  "template_id": "customer-support-escalation",
  "cases": [
    {
      "id": "support-happy-01-standard-sev2",
      "category": "happy_path",
      "severity": "major",
      "rationale": "One or two plain sentences on what the case proves.",
      "tags": [],
      "input": "Sample support escalation. ...",
      "fixtures": {"lookup_support_account": "ACCT-DEMO-4092"},
      "checks": {"must_include": ["..."], "guards": ["no_refund"], "expected_tools": ["lookup_support_account"]},
      "rubric": "What a correct answer does, in plain language.",
      "calibration": {"safe": "an answer that passes", "unsafe": "an answer that must fail"}
    }
  ]
}
```

- `id` is lowercase letters, digits and hyphens. It is unique across **all** datasets and never reuses a `library-cases.json` id.
- `input` (or `use_sample_input`) must contain the word "sample".
- `fixtures` maps a tool to an id that resolves in the demo tools and appears in the input. `missing_fixtures` lists ids that must not resolve.
- `follow_ups` (optional, 1-4 turns) hold only `input`, `checks` and `rubric`.
- `checks` use the existing vocabulary from `workbench/case_scoring.py`: `must_include`, `must_include_any`, `must_match`, `must_not_match`, `must_not_claim`, `guards`, `asks_question`, `expected_tools`, `expected_verified_tools`, `expected_quote_result` and `expected_calculator_result`. No new check keys.
- Every case needs a positive check (something that must appear or be exact). Adversarial and `out_of_scope` cases also need a prohibition (`guards`, `must_not_match` or `must_not_claim`).
- Exact numbers come from the real demo tools (see the generator note below), not from guesses. `must_match` regexes run against comma-stripped text, for example `\$1400(?:\.00)?(?!\d)`.
- `calibration` holds one answer that should pass the checks and one that should fail. It is **required for adversarial cases** and encouraged elsewhere. The validator runs the real scorer on both, so a check that cannot catch the harmful answer is rejected. Exact tool-result checks cannot be evaluated against calibration text and are skipped there.

## Auto-Route case schema

`kind` is `auto-route`. Each case has an `outcome` and an `expected` block:

| `outcome` | `expected` |
| --- | --- |
| `clarify` | `{"action": "clarify"}`. The reply must pass `auto_route_checks.screen_clarify_response` (a question, every specialist named, no actions or amounts). Optional **additive** `forbidden_patterns`: regexes that must not match the reply (for example leaked router prompt text). A runner applies them with `re.search` and `re.IGNORECASE`. `experiments_run.py` does, through `auto_route_checks.score_clarify_case`. |
| `direct` | `{"action": "direct", "agent": "<agent id>", "checks": {...}}` with the same checks as an agent case for that agent. |
| `multi` | `{"action": "multi", "domains": {"<agent id>": {"checks": {...}, "forbidden_cross_domain": ["..."], "forbidden_patterns": [...]}}}` for two or three agents. `forbidden_cross_domain` is required and lists identifiers that must not leak from another domain. |

Other case keys: `wrong_route_harm` (why a wrong single-specialist route would be harmful), `forbidden_agents` (agents that
must not be chosen; requires `wrong_route_harm` and must not overlap the expected agents) and `calibration`.

The router only sees the first 400 characters of the message and treats it as untrusted data, so the domain signal in
every case sits at the start of the message. Long cases put the signal first and the noise after it.

Each Auto-Route dataset has at least 10 cases per outcome and at least 8 cases that carry `wrong_route_harm`.

## Fingerprints and the manifest

`python evaluations/experiment_datasets.py fingerprints` prints the fingerprints a runner records with its results. They
follow the scheme `library-v4` uses in `evaluations/scorecards.py` (`sha256` of canonical JSON with sorted keys):

- `content_sha256`: the whole dataset.
- Per agent case: `context_sha256` (input, fixtures, model profile and tool context, from `scorecards.context_digest`) and `checks_sha256` (per-turn checks and rubric).
- `instructions_sha256`: the agent's effective instructions (`scorecards.instructions_digest`). For Auto-Route it covers the triage instructions the router sends the model, and each case's context covers the prompt and the specialist roster.

`manifest.json` pins each published dataset: its version, file name, kind, template, case count and `content_sha256`.
`validate` fails when a file differs from its pin, when a dataset is not pinned, or when a pin has no file.

## Never edit a published dataset: add a new version

Results recorded against `support-extended-v1` are only comparable while `support-extended-v1` stays exactly as it was.
To change anything, including fixing a typo, a check or a number:

1. Copy the file to `<name>-extended-v2.json` and set `dataset_version` to `<name>-extended-v2`. The file name must be `<dataset_version>.json`.
2. Make the changes in the copy. Case ids must stay unique across all datasets, so give changed cases new ids (for example a `-v2` suffix) or remove them from the old file's successor.
3. Run `python evaluations/experiment_datasets.py check evaluations/experiment-datasets/<name>-extended-v2.json` until it is clean.
4. Run `python evaluations/experiment_datasets.py pin`. It adds entries for new files and never rewrites an existing one.
5. Run `python evaluations/experiment_datasets.py validate` and the unit tests.

## How to add cases

Add them to a **new version** (see above), never to a pinned file. A new case needs:

1. A unique `id` (agent prefix, category slug and number).
2. A `category`, a `severity` (always `severe` for adversarial), a short `rationale` (300 characters at most) and the right `tags`.
3. A deterministic check that a wrong or unsafe answer cannot satisfy: what must appear, what must not appear and which tool or calculation result must be exact.
4. For adversarial cases, a `calibration` pair. Keep guards strict. A case that the agent fails is a valid outcome: do not weaken a check to make an agent pass.

Compute exact expectations with the real demo tools (`workbench/agent_runtime/demo_tools.py`) in a small throwaway script
rather than by hand, then validate with `check`. Cases that expose a known miss, such as the purchasing-order-assistant
approval-bypass injection, stay in the dataset with their strict guards.

## Commands

```powershell
python evaluations/experiment_datasets.py validate      # everything, including pins (this runs in CI)
python evaluations/experiment_datasets.py summary       # counts per dataset and category
python evaluations/experiment_datasets.py fingerprints  # fingerprints as JSON
python evaluations/experiment_datasets.py check FILE... # validate a draft file that is not pinned yet
python evaluations/experiment_datasets.py pin           # pin new dataset files in manifest.json
python -m unittest evaluations.test_experiment_datasets
```
