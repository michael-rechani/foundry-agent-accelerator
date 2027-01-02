# Roadmap: agent benchmarking platform

[Home](../README.md) / [Docs](README.md) / Benchmarking roadmap

The gap analysis and numbered slices below are the original planning snapshot,
not a description of what ships today. Progress is tracked in
[#898](https://github.com/michael-rechani/foundry-agent-accelerator/issues/898).

## What ships now

This describes the source in this checkout, not the version deployed in any
particular subscription. The
[first comparison checklist](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1045)
separates product work from live acceptance.

| Area | Current behavior |
| --- | --- |
| Connect and run | Benchmarks discovers agents and pinned versions in the configured Foundry project. Lab and CLI Quick Checks share benchmark-core code. Optional private Cosmos storage checkpoints Lab runs and preserves partial results on interruption; saved suites are versioned and expire. |
| From Quick Check to Chat | In a private Lab, an operator can [link a passing version to shared Chat](demos.md#from-quick-check-to-chat) without publishing it. Auto-Route needs separate approval. Quick Checks are indicative, not comparable Benchmark runs. |
| Results and comparison | Results, Trends, and Compare report checked outcomes, latency, and estimated costs, including cost per passed task where measured. Compare matches runs on the same saved test set, shows the verdict and evidence first, and supports test-level inspection. |
| Sharing and quality | Saved scorecards and comparisons offer redacted exports and presentation views. Optional Foundry quality scores count toward the run's estimate and cap; they aren't part of the deterministic Compare verdict. Kept answer text is opt-in, owner-only, and never stored in the scorecard. |
| Router cost | [#992](https://github.com/michael-rechani/foundry-agent-accelerator/issues/992) bounds reservations using a verified candidate list. The setting needs [platform and Lab rollout checks](lab-release-and-rollback.md#release-a-change-that-also-needs-terraform); without it the Lab uses the full price list. This is distinct from [#985's recorded v8 checks](https://github.com/michael-rechani/foundry-agent-accelerator/issues/985#issuecomment-8203643717), which priced individual calls using reported models and tokens. Neither is a bill. |
| Live readiness | The [fresh-install rehearsal](https://github.com/michael-rechani/foundry-agent-accelerator/issues/731) and [Cosmos recovery rehearsal](https://github.com/michael-rechani/foundry-agent-accelerator/issues/723) still require approved private test environments. See [Lab evaluation settings](lab-evaluations.md#settings) for what is off by default. |

Completed slices in the tracker: S2–S7, S9, S10 and S13–S18. S1 and S8 are built
but still need a live check. S11 and S12 need roles or identities that haven't
been approved. The scripted Chat rehearsal doesn't verify [live version pinning](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895),
[fresh sign-in to a shared comparison](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1031)
or [who can read trace content](https://github.com/michael-rechani/foundry-agent-accelerator/issues/856).

## Original planning snapshot

Written against `main` at `4a2cd16c` (28 December 2026). Benchmark integrity (scoring consistency, stored versus
recomputed verdicts, readiness wording, substring matching, failure taxonomy and small-sample guards) is being
reviewed separately. This page only marks where that work gates a slice (**⛔ integrity gate**).

| Slice | Issue | Slice | Issue | Slice | Issue |
| --- | --- | --- | --- | --- | --- |
| S1 | [#895](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895) | S2 | [#899](https://github.com/michael-rechani/foundry-agent-accelerator/issues/899) | S3 | [#900](https://github.com/michael-rechani/foundry-agent-accelerator/issues/900) |
| S4 | [#901](https://github.com/michael-rechani/foundry-agent-accelerator/issues/901) | S5 | [#902](https://github.com/michael-rechani/foundry-agent-accelerator/issues/902) | S6 | [#903](https://github.com/michael-rechani/foundry-agent-accelerator/issues/903) |
| S7 | [#904](https://github.com/michael-rechani/foundry-agent-accelerator/issues/904) | S8 | [#905](https://github.com/michael-rechani/foundry-agent-accelerator/issues/905) | S9 | [#906](https://github.com/michael-rechani/foundry-agent-accelerator/issues/906) |
| S10 | [#897](https://github.com/michael-rechani/foundry-agent-accelerator/issues/897) | S11 | [#907](https://github.com/michael-rechani/foundry-agent-accelerator/issues/907) | S12 | [#908](https://github.com/michael-rechani/foundry-agent-accelerator/issues/908) |
| S13 | [#909](https://github.com/michael-rechani/foundry-agent-accelerator/issues/909) | S14 | [#910](https://github.com/michael-rechani/foundry-agent-accelerator/issues/910) | S15 | [#911](https://github.com/michael-rechani/foundry-agent-accelerator/issues/911) |
| S16 | [#912](https://github.com/michael-rechani/foundry-agent-accelerator/issues/912) | S17 | [#896](https://github.com/michael-rechani/foundry-agent-accelerator/issues/896) | S18 | [#913](https://github.com/michael-rechani/foundry-agent-accelerator/issues/913) |

---

## 1. Where the Lab stood at the snapshot

The Lab already has two evaluation engines that don't share code:

1. **Lab-native Quick Check** (`workbench/lab_evaluations.py`, 53 KB; `EvaluateAgentView.tsx`; docs `docs/lab-evaluations.md`).
   It's off by default, capped per run (≤ $100, default $1), runs one job across the whole Lab, executes cases
   sequentially in an in-process `asyncio` task, the UI polls every 2 s, and it keeps no prompt or response text. It targets
   library agents, Lab-published agents and an instructions-only imported blueprint. Custom questions are capped at 5, and
   their optional expected point (**words the answer must contain**) is checked by **case-insensitive substring**.
2. **CLI experiment runner** (`evaluations/experiments*.py`). This is much stronger: a deployed agent is called by
   `agent_reference` (with a version per config), with repeats, checkpoint/resume, a plan with a spend estimate, regex/guard checks,
   paired bootstrap statistics on case clusters (`experiments_stats.paired_pass_summary`, `experiments_verdict.compare_pair`),
   an optional Foundry `builtin.intent_resolution` judge, a JSON report schema and a Markdown renderer.

`evaluations/foundry_evaluators.py` separately wraps TaskAdherence, IntentResolution, TaskCompletion and
ToolCallAccuracy as cloud evaluation runs, and `continuous_evaluation.py` manages Foundry continuous-eval rules and red-team
schedules. The UI has a good scorecard, trends and report list (`frontend/src/evaluate-report/**`) with hand-built
SVG charts, light/dark themes and three looks, and a recorded GitHub Pages tour (`src/tour/recorded-api.ts`).

**Bottom line:** the measurement and statistics pieces are good. The product around them is not there yet: Connect,
durable runs, live progress, comparison UX, export and multi-project identity. The biggest structural risk is the
**split engine**. Every benchmark feature built on `lab_evaluations.py` is built twice or built on the weaker engine.

---

## 2. Gap analysis (prioritized)

Legend: ✅ exists · 🟡 needs improvement · ❌ missing. P0 = blocks the first end-to-end workflow; P1 = needed for a
credible "Benchmark" level; P2 = Regression/enterprise depth.

### P0: first end-to-end workflow

| Area | Status | Evidence / critique |
|---|---|---|
| **Connect: pick an existing Foundry agent** | ❌ | The Evaluate picker only lists the Lab registry, Lab-created agents and the imported blueprint (`workbench/app.py:128–139`, `lab_evaluations.py:193–249`). The CLI can target `deployed_agent.name` + `agent_version`, but nothing lists agents or versions. The Lab MI already has **Foundry User / Azure AI User** on its project (`workbench/infra/main.tf:499–502`), which allows listing agents in *that* project, so a single-project Connect needs **no new RBAC**. |
| **Single evaluation engine** | 🟡 critical | `lab_evaluations.py` re-implements case selection, scoring, pricing and reporting. `lab_evaluation_cases.json` and `lab_model_prices.json` are **copies**, kept in sync by a test, because the image excludes `evaluations/`. The Lab therefore lacks repeats, paired stats, judge and `agent_reference` versions, and the CLI lacks live progress, caps per caller and Cosmos storage. **Challenge:** copying files to avoid packaging is a false economy now. Extract a shared `benchmark_core` (target adapters, case model, run loop, metric provenance, report) and ship it in the image. |
| **Run engine: durable, live, cancellable** | 🟡 | The run is an in-memory `asyncio` task, Lab-wide singleton (`busy`), not replica-safe (`lab_evaluations.py:715–780, 1038–1065`), with 2 s polling and no ETA. Stop is task cancellation; restarting a revision silently loses running jobs. ACA can scale out, and a singleton without a lease breaks there. |
| **Metric provenance (measured / estimated / unavailable)** | 🟡 ⛔ | `null` marks missing values and `unknownCostEstimateUsd` separates fallback estimates from estimates based on tokens. There is no **per-metric** provenance field in `experiment-report.schema.json` or the Lab report. A five-question substring check is not release approval. |
| **Export** | ❌ | No report download in the evaluation views (only chat export in `ChatTopbar.tsx`). The CLI renders Markdown. A customer meeting needs a one-click redacted PDF/Markdown/JSON. |

### P1: credible "Benchmark" level

| Area | Status | Evidence / critique |
|---|---|---|
| Datasets & reusable suites | 🟡 | The CLI reads `library-cases.json`-shaped files keyed on `template_id`, which is Lab-shaped. The Lab accepts 5 typed questions only and stores none of them. Missing: CSV/JSONL import with column mapping, saved suites, versioned suite fingerprints, and rubric types beyond substring (regex, must-not, LLM-graded expectation). Saving suites conflicts with "no persisted prompts by default", so it needs explicit opt-in storage with a TTL. S14 shares saved suites across the Lab behind Entra sign-in: every signed-in Lab user can use and export them, and only a suite's creator can change or delete it. |
| Foundry evaluators reuse | 🟡 | Two paths: the judge in experiments (IntentResolution only) and `foundry_evaluators.py` (4 evaluators, separate CLI). **No Groundedness, Relevance, Coherence, Fluency, ResponseCompleteness or RAI evaluators** in either. Nothing in the Lab UI. **Challenge:** don't grow `case_scoring`'s deterministic rubric into a proprietary quality model. Use Foundry evaluators for quality and keep deterministic checks for hard business rules. |
| Tool-call evidence for deployed agents | 🟡 | `docs/experiments-own-agents.md` refuses `expected_tools` for deployed agents ("tool receipts not visible"). Responses API output usually contains tool-call items (function/MCP/file_search/web_search calls). Verify which item types hosted and prompt agents emit. If present, they feed ToolCallAccuracy without new infrastructure. Treat this as an assumption until a recorded response proves it. |
| Latency depth | 🟡 | The runner reports request-duration p50/p95. It does not measure **streaming TTFT**, p99, or throughput. Streaming already exists in chat (`use-chat-submit.ts`, SSE) and could be reused by the runner. |
| Reliability | 🟡 | Errors stop a run and blocks are recorded. There's no taxonomy of timeout / 429 / 5xx / content-filter with rates, no retry policy, and no per-run error budget. |
| Consistency across repeats | 🟡 | Repeats exist in the CLI only. Consistency is shown as a pass-rate range, not a per-case agreement rate. |
| Cost per successful task | ❌ | Cost per 100 conversations exists. Cost ÷ passed cases doesn't, and neither does judge/evaluator spend as its own labeled line in the Lab. |
| Side-by-side compare | 🟡 | The CLI compares configs with paired stats. The Lab scorecard compares against a *reference setup* only. Lab runs have the single config `this-agent` with "no comparisons" (`docs/lab-evaluations.md`). There is no compare UI for two agents or versions run under equivalent conditions. |
| Multi-turn | 🟡 | Supported for library follow-ups only. There's no generic conversation-case schema for customer suites. |
| Report ownership | 🟡 | Run list and detail aren't owner-scoped (only Stop checks the caller). Fine for a shared demo Lab, wrong for a customer tenant with several teams. Make it a setting, defaulting to owner-scoped when Entra is on. |
| Failure heatmap + drill-down | 🟡 | There's a stacked bar, failed-case list and "View trace" (no Q/A text). **Challenge:** a benchmark you can't read the failing answer of isn't actionable. Add *session-ephemeral* answer retention: held in memory, visible only to the owner, discarded at run end or after N hours, opt-in, so the default stays "no persistence". |

### P2: Regression and enterprise depth

| Area | Status | Evidence / critique |
|---|---|---|
| Multi-project / tenant discovery | ❌ | Single configured project via MI. No ARM discovery. **Challenge:** granting the Lab MI read access across the tenant would breach least privilege. Do it in two steps: (a) an operator-configured list of connected projects (MI gets Foundry User on each, reviewed in Terraform); (b) **delegated** discovery where the signed-in user's token lists only *their* authorized projects. (b) needs OBO with an MI-as-federated-credential, so no client secret. Easy Auth's token store is disabled today (`workbench/infra/entra-auth.tf:112–150`). |
| Model-deployment baselines | ❌ | You can't benchmark "agent vs raw model deployment" or list deployments. The CLI's `agent_folder` mode sends plain chat to a deployment, which is close but not exposed. |
| Regression over versions | 🟡 | Trends exist (`evaluate_trends.py`, `TrendsView.tsx`) and correctly refuse to compare different custom test sets. But custom questions get a new test set every run because nothing is stored, so **regression on customer suites is impossible by design today**. A saved suite (P1) unblocks it. Scheduling should reuse Foundry continuous-eval rules (`continuous_evaluation.py`), not a new scheduler. |
| AI-generated cases | 🟡 | `workbench/draft_cases.py` and `draft_revision.py` exist for agent design. Not wired to the benchmark suite flow with human approval. |
| Customer-hosted API adapter | 🟡 | [#896](https://github.com/michael-rechani/foundry-agent-accelerator/issues/896): opt-in adapter, API, Evaluate picker and Terraform inputs, offline tests only ([guide](customer-endpoints.md)). A live trial needs approval ([#922](https://github.com/michael-rechani/foundry-agent-accelerator/issues/922)). |
| Presentation mode | 🟡 | A top-bar presenter mode exists, but nothing is designed for benchmark storytelling (large scorecard, hide IDs, redaction toggle). |
| Improve loop | 🟡 | `design_loop.py`, `optimizer_dataset.py` and `docs/agent-optimizer.md` exist but aren't linked from failures ("turn these 4 failures into an optimization dataset"). |
| IA / landing | 🟡 | 14 hash views orchestrated by `ChatWorkspace.tsx` (40 KB). Evaluate, Experiments, Trends and Performance are four sibling tabs with overlapping purpose. Chat is the landing view. A benchmark-first product needs one **Benchmarks** area with a guided flow, and Chat, Voice, Library and Architecture moved to secondary navigation. |
| Visualisations | 🟡 | Hand-built SVG charts (pass-rate trend, reply-time strip, results by kind). Missing: quality × latency × cost trade-off scatter, case × config failure heatmap, baseline delta chips with intervals. Keep hand-built SVG (no new dependency, theme-aware), but standardise a small chart kit first. |
| Privacy defaults | ✅ | No text persisted, 30-day Cosmos TTL (`workbench/infra/lab-evaluations.tf:71–80`), private Cosmos with Entra only, MI, telemetry events free of content. Keep this as a non-negotiable. |
| Cost controls | ✅/🟡 | Per-run cap, daily turn budgets, pause switch and a no-list-price refusal are solid. Missing: a live spend meter and evaluator/judge spend inside the cap. |
| Infra posture | ✅ | Private ACA, Terraform/AVM, optional Front Door/APIM. Note `terraform/apim.tf:69` `public_network_access_enabled = true`. It's out of scope here, but no benchmarking slice may depend on it. |

### Design decisions I'd challenge

1. **Two engines.** Covered above. Consolidate before adding metrics, or every metric is built twice.
2. **Release approval from a verdict.** A Quick Check describes only the cases tested. Use "Quick Check: 4 of 5 answered as expected (indicative only)". Reserve verdict language for Benchmark runs that pass the small-sample guards. ⛔ integrity.
3. **Lab-wide singleton run.** Right for a $1 demo cap, wrong for self-service. Replace it with per-caller concurrency limits and a Cosmos lease.
4. **MI for every Foundry call.** Fine for the Lab's own project. For "my authorized projects" the user's identity must be the authorization boundary, or the Lab becomes a privilege-escalation path (any signed-in user can benchmark any project the MI can reach).
5. **Substring as the only custom check.** Users read it as correctness. Offer "answer present", regex and must-not checks, plus a Foundry-evaluator judgment, each labeled by type.
6. **Evaluate / Experiments / Trends / Performance as four peers.** That's the engineering pipeline, not the user's job. Merge them into Benchmarks → Run, Results, Compare, History.

---

## 3. What to do with [#895](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895), [#896](https://github.com/michael-rechani/foundry-agent-accelerator/issues/896) and [#897](https://github.com/michael-rechani/foundry-agent-accelerator/issues/897)

| Issue | Recommendation |
|---|---|
| **[#895](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895)** (CLI: name + questions) | **Expand and re-scope** as "Quick Check an existing Foundry agent". Keep the CLI acceptance criteria, but deliver it on the shared core with the Lab GUI as the primary surface and the CLI as a thin wrapper. Drop "no frontend changes". Split it across slices S1 (Lab end to end), S2 (shared core) and S5 (CLI parity). |
| **[#896](https://github.com/michael-rechani/foundry-agent-accelerator/issues/896)** (customer endpoint adapter) | **Keep separate, sequence late (S17)**, labeled `needs-approval`. Reword it as "target adapter #2" on the shared core's `TargetAdapter` interface from S2, so the adapter becomes a plug-in rather than a fork. The Foundry Quick Check must gain no steps. |
| **[#897](https://github.com/michael-rechani/foundry-agent-accelerator/issues/897)** (quality, latency and cost report + version compare) | **Expand** into the Benchmark-level scorecard: metric provenance (S3), Foundry evaluators (S8), reliability and TTFT (S9), compare (S10). Close it when S10 ships. Its "mark unsupported tool checks unavailable" requirement belongs in S3. |
| **New** | Filed: tracking epic [#898](https://github.com/michael-rechani/foundry-agent-accelerator/issues/898) and one issue per slice (see the table at the top). [#895](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895) is now S1, [#897](https://github.com/michael-rechani/foundry-agent-accelerator/issues/897) is S10 and [#896](https://github.com/michael-rechani/foundry-agent-accelerator/issues/896) is S17. |
| [#751](https://github.com/michael-rechani/foundry-agent-accelerator/issues/751) / [#731](https://github.com/michael-rechani/foundry-agent-accelerator/issues/731) / [#723](https://github.com/michael-rechani/foundry-agent-accelerator/issues/723) | Independent evidence and ops drills. Not on the critical path. [#731](https://github.com/michael-rechani/foundry-agent-accelerator/issues/731)'s measured costs would improve the cost-estimate copy in S1 and S6. |
| PRs [#882](https://github.com/michael-rechani/foundry-agent-accelerator/issues/882), [#883](https://github.com/michael-rechani/foundry-agent-accelerator/issues/883), [#885](https://github.com/michael-rechani/foundry-agent-accelerator/issues/885) | Sample-agent prompt fixes that touch `agent_scorecards.json`, `recorded_answers.json` and evidence JSONL. **Merge before S3**, because they churn the same report fixtures. |
| PR [#894](https://github.com/michael-rechani/foundry-agent-accelerator/issues/894) | README "customer entry paths". Merge it, then update its "simpler bring-your-own-agent experience still to be built" wording when S1 lands. |

---

## 4. Implementation roadmap

Conventions. **FE** = touches `workbench/frontend/**`: merging it republishes the public GitHub Pages Lab tour, so each FE slice must
update `src/tour/recorded-api.ts` fixtures or keep new screens out of the tour, and refresh screenshots per
`docs/images/README.md`. **Infra/RBAC** = needs Terraform or role changes and approval. Sizes: S ≤ 1 day,
M 2–4 days, L 5–8 days. Every FE slice is accepted with Playwright desktop screenshots (light and dark) plus a manual
browser check. There are no mobile checks, per repo policy.

### Phase 1: first end-to-end workflow (Connect → Quick Check → Results → Export)

**S1 ([#895](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895)). Quick Check an existing agent in the connected project** ← *recommended first slice*
- **Goal:** In Evaluate, a user sees a "Your Foundry agents" group listing the agents (and versions) in the Lab's connected project, picks one, types up to 5 questions, and runs a capped Quick Check by `agent_reference`. Results open in the existing scorecard with the label "Quick Check, indicative".
- **Files:** `workbench/foundry_gateway.py` (adds `list_project_agents()` and `list_agent_versions()`, read-only, cached 60 s); `workbench/lab_evaluations.py` (new agent kind `foundry`, resolver, `agent_reference` turn function, custom set only, pricing from the reported model or refusal with `no_list_price`); `workbench/app.py` wiring; `workbench/tests/test_lab_evaluations.py` and a new `test_foundry_discovery.py`; FE `EvaluateAgentView.tsx` and `evaluate-client.ts` (group, version select, "indicative" badge); tour fixture; `docs/lab-evaluations.md`.
- **Backend / FE / infra:** yes / yes (small) / **none**. The existing Foundry User role covers listing and invoking in its own project. This is an assumption to verify in a live, approved smoke run.
- **Tests:** mocked `AIProjectClient.agents.list` covers empty, paged, permission-denied and hosted-vs-prompt cases. Run tests cover version pinning, an unknown model price (refused), cancel, and no text in the report or logs. A Playwright test with a mocked API takes screenshots of picker, running and result states.
- **Acceptance:** with run gating on and a mocked gateway, a project agent is listed, runnable and stoppable. The report states the agent name@version and labels the check type ("substring" or "answer present"). The scorecard does not imply release approval. No new role, endpoint or setting.
- **Depends on:** ⛔ the integrity fix for the readiness label (or S1 hard-codes "indicative" for kind `foundry`). **Risk:** low–medium (SDK list API shape; hosted agents may not support version pinning the same way). **Size:** M.

**S2 ([#899](https://github.com/michael-rechani/foundry-agent-accelerator/issues/899)). Shared `benchmark_core` (engine consolidation)**
- **Status:** first step in progress. `workbench/benchmark_core/` now holds the single copy of the cases and prices, the case model, pricing, the failure taxonomy, the target interface and the result builder; both engines call it and the copied JSON files are gone. Still to do: a shared run loop and moving the CLI's target adapters onto the `Target` interface.
- **Goal:** One package for `TargetAdapter` (library template, Lab-published, Foundry agent ref, imported blueprint; later endpoint/model), the case model (single and multi-turn, check types), the run loop (sequential, pluggable concurrency, cap hooks, cancel token, event callbacks), pricing and the report builder. `lab_evaluations.py` and `experiments_run.py` both call it. The image ships it, so `lab_evaluation_cases.json` and `lab_model_prices.json` copies are removed.
- **Files:** new `evaluations/benchmark_core/**` (or top-level `benchmark_core/`); `evaluations/experiments_run.py`, `case_scoring.py` reuse; `workbench/lab_evaluations.py` (shrinks); `workbench/Dockerfile` and `.dockerignore`; tests in both suites; `workbench/tests/test_*copies*` removed.
- **Backend / FE / infra:** yes / no / Dockerfile only (no Azure change). **Tests:** a golden test that renders the same report from both entry points; the existing 585 eval and ~900 workbench tests stay green. **Acceptance:** no behavior change, identical committed reports, and `scorecards.py check` passes.
- **Depends on:** S1 merged (to avoid conflicts in `lab_evaluations.py`); ⛔ integrity decisions on scoring (the core must embed the agreed scorer). **Risk:** medium–high (broad refactor). **Size:** L.

**S3 ([#900](https://github.com/michael-rechani/foundry-agent-accelerator/issues/900)). Metric provenance and honest labels** ⛔
- **Goal:** Each metric in the report carries `provenance: measured | estimated | unavailable | not_applicable` with a reason. The scorecard shows a small badge and a tooltip. Readiness becomes level-aware: Quick Check gives an indicative sentence only; Benchmark gives a verdict only when the guards pass. Unsupported tool checks show as **Unavailable**, never as passed (from [#897](https://github.com/michael-rechani/foundry-agent-accelerator/issues/897)).
- **Files:** `evaluations/experiment-report.schema.json`, `experiment_report.py`, `experiments_render.py`, `benchmark_core` report builder; FE `evaluate-report/report-model.ts`, `Scorecard.tsx`, a new `ProvenanceBadge.tsx`; committed report fixtures regenerated.
- **Backend / FE / infra:** yes / yes / no. **Tests:** schema tests; render snapshot; a unit test that Quick Check labels only report the observed result; Playwright screenshot of the badges.
- **Depends on:** integrity session output; S2 (or apply to both engines if S2 slips); PRs [#882](https://github.com/michael-rechani/foundry-agent-accelerator/issues/882), [#883](https://github.com/michael-rechani/foundry-agent-accelerator/issues/883) and [#885](https://github.com/michael-rechani/foundry-agent-accelerator/issues/885) merged. **Risk:** medium (fixture churn). **Size:** M.

**S4 ([#901](https://github.com/michael-rechani/foundry-agent-accelerator/issues/901)). Run engine v2: durable jobs and live progress**
- **Implementation:** The Run page keeps the existing polling route instead of adding SSE. Each response contains the
  saved case checkpoints, so reconnecting does not need an event cursor. Cosmos uses conditional admission and worker
  leases; interrupted jobs keep partial results and are not resumed.
- **Goal:** Run state lives in the existing evaluation Cosmos container (still metadata only) with a lease/ETag, so it works across replicas. Concurrency is per caller and per Lab (configurable) instead of a Lab-wide singleton. Progress streams over **SSE** (`GET /api/evaluate/runs/{id}/events`) with per-case events (started, finished: pass / fail / blocked / error, latency, spend so far), elapsed time, ETA and live spend against the cap, with polling as fallback. Cancel is durable. An orphaned run becomes `interrupted` on restart instead of vanishing.
- **Files:** `benchmark_core` run loop events; `workbench/lab_evaluations.py` (store, lease, SSE route); `workbench/request_guard.py` (SSE headers); FE `EvaluateAgentView.tsx` with a new `RunProgress.tsx` (case strip, elapsed, spend meter, Stop); `docs/lab-evaluations.md`.
- **Backend / FE / infra:** yes / yes / **no new resources** (reuses the container; doc notes RU impact). **Tests:** lease contention with two fake replicas; SSE reconnect with `Last-Event-ID`; cancel mid-case; restart turns the run into `interrupted`; Playwright screenshot of the live run state and cancel.
- **Depends on:** S2. **Risk:** medium (SSE through Front Door/ACA buffering; chat SSE proves the path). **Size:** L.

**S5 ([#902](https://github.com/michael-rechani/foundry-agent-accelerator/issues/902)). CLI parity for [#895](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895)**
- **Goal:** `python evaluations/experiments.py quick --agent NAME [--version V] --question "…" [--expect "…"] [--questions-file f.csv]` gives an offline plan by default and needs `--live --max-cost-usd` to call the agent. It reuses the core and the renderer. Includes a fictional BYO dataset example.
- **Files:** `evaluations/experiments.py`, `benchmark_core`, `evaluations/experiment-datasets/examples/byo-quick.csv`, `docs/experiments-own-agents.md`, tests. **Backend only.** No FE, no infra.
- **Tests:** mocked agent covers plan, errors, report, and no prompt/response in logs or report. **Acceptance:** [#895](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895)'s checklist. **Depends on:** S2. **Risk:** low. **Size:** S–M.

**S6 ([#903](https://github.com/michael-rechani/foundry-agent-accelerator/issues/903)). Export a redacted report**
- **Goal:** From any finished run there are three exports: **Markdown**, **JSON** (schema-valid) and **Print/PDF** (print stylesheet). The redaction toggle defaults on: agent and project names can be pseudonymised, case IDs only, and question/answer text is never present. Each export has a header with method, limits and provenance legend.
- **Files:** FE `evaluate-report/ExportMenu.tsx`, `print.css`, `Scorecard.tsx`; backend `GET /api/experiments/{id}/export?format=md|json` reusing `experiments_render`. Tour fixture.
- **Backend / FE / infra:** yes (small) / yes / no. **Tests:** render tests; a redaction test (no names when the toggle is on); Playwright download and print-preview screenshot. **Depends on:** S3 (to export the provenance legend). **Risk:** low. **Size:** M.

### Phase 2: Benchmark level

**S7 ([#904](https://github.com/michael-rechani/foundry-agent-accelerator/issues/904)). Information architecture and benchmark-first shell** (FE)
- **Goal:** A new top-level **Benchmarks** area with a stepper (Connect → Configure → Run → Analyze → Compare → Improve) and a landing dashboard. Evaluate, Experiments, Trends and Performance fold into Benchmarks/{Runs, Results, Compare, History, Pricing}, with legacy hashes redirected. Chat, Voice, Library, Build, Architecture and Developer tools move to a secondary "Workspace" nav group. Behind a setting until S10 ships, with the default landing configurable (`benchmarks` or `chat`).
- **Files:** `navigation.ts`, `ChatWorkspace.tsx` (extract `AppShell.tsx` and `BenchmarksArea.tsx`), new `benchmarks/**`, tour app, tests, `docs/lab-pages-and-access.md`.
- **FE only.** **Tests:** hash redirect unit tests; Playwright screenshots of nav, landing and each step (empty, loading, error). **Depends on:** none functionally, but it conflicts with S1, S4 and S6 FE files, so schedule it after S6 or coordinate file ownership. **Risk:** medium (large FE diff, tour republish). **Size:** L.

**S8 ([#905](https://github.com/michael-rechani/foundry-agent-accelerator/issues/905)). Foundry evaluators in the run** (needs-approval for live validation)
- **Goal:** An optional post-run quality pass using Foundry built-in evaluators: IntentResolution, TaskAdherence, Relevance, Coherence, plus Groundedness when context or citations are captured and ToolCallAccuracy when tool-call items are captured from Responses output. Evaluator spend appears as its own labeled line inside the cap. The judge deployment is chosen from the project's deployments.
- **Files:** `evaluations/foundry_evaluators.py` merged into `benchmark_core/evaluators.py`; `experiments_judge.py`; capture tool-call output items in the Foundry adapter; Lab config `WORKBENCH_LAB_EVALUATION_JUDGE_DEPLOYMENT`; FE results "Quality (Foundry evaluators)" panel.
- **Status:** Backend, Terraform setting (`lab_evaluation_quality_scores_enabled`, default off) and Compare deltas are in the first PR; the Configure toggle and results and Compare panels follow. Role finding: Foundry User on the project covers creating evaluations, but the judge call needs Foundry User on the Foundry account, which `evaluation_caller_principal_ids` grants.
- **Backend / FE / infra:** yes / yes / possibly a role (the evaluator run may need project data-plane permissions already covered by Foundry User, which needs verification). **Tests:** mocked evaluator API; missing-evidence turns into `unavailable`; spend accounting. **Depends on:** S2, S3. **Risk:** medium (preview APIs, retention of inline eval text, which `docs/evaluations.md` already warns about). **Size:** L.

**S9 ([#906](https://github.com/michael-rechani/foundry-agent-accelerator/issues/906)). Reliability, consistency and TTFT**
- **Goal:** Repeats (1–5) in the Lab. A per-case agreement rate. An error taxonomy (timeout / throttled-429 / service-5xx / blocked / client) with rates. A bounded retry policy with recorded retries. **Streaming TTFT** via `stream=True`, with p50/p95/p99 E2E. Cost per successful task.
- **Files:** `benchmark_core` (adapter streaming, stats); `experiments_stats.py`; schema; FE KPI tiles. **Backend / FE.** No infra.
- **Tests:** fake adapters for 429/timeout sequences; TTFT from a stub stream. **Depends on:** S2, S3. **Risk:** low–medium. **Size:** M.

**S10 ([#897](https://github.com/michael-rechani/foundry-agent-accelerator/issues/897)). Compare (closes [#897](https://github.com/michael-rechani/foundry-agent-accelerator/issues/897))**
- **Status:** the Compare step compares 2–4 **saved** runs of one test set and fingerprint (read-only
  `GET /api/comparisons`; see [Compare](lab-evaluations.md#compare)). It reuses `verdict_rules.compare_all`, the
  heatmap drawer, presenter view and redacted export. The Run step can start one Benchmark over 2–4 targets
  ([#968](https://github.com/michael-rechani/foundry-agent-accelerator/issues/968)): they run one after another as
  ordinary Benchmark runs under one cap, and open in Compare with the baseline chosen at start; see
  [Compare several targets in one run](lab-evaluations.md#compare-several-targets-in-one-run). A **Benchmark run** in the Lab
  (Standard checks or a saved suite version, 3–5 repeats, standard scoring for any target, Foundry agents included)
  makes runs a customer starts comparable; see [Benchmark runs](lab-evaluations.md#benchmark-runs).
- **Goal:** Pick 2–4 targets (agent versions, agents or later model deployments) and the same suite, repeats and cap, then run as one comparison. The results show side-by-side scorecards with **baseline delta chips** (paired interval from `paired_pass_summary`), a quality × latency × cost **trade-off scatter**, and an "inconclusive" state when the guards fail.
- **Files:** `benchmark_core` multi-config runs; `lab_evaluations.py` API `POST /api/evaluate/comparisons`; FE `benchmarks/compare/**`, `charts/TradeoffScatter.tsx`, `DeltaChip.tsx`.
- **Backend / FE.** No infra. **Tests:** paired-stats parity with CLI; guard states; Playwright screenshots (conclusive, inconclusive). **Depends on:** S3, S4, S7 (shell), ⛔ integrity (verdict guards). **Risk:** medium. **Size:** L.

**S11 ([#907](https://github.com/michael-rechani/foundry-agent-accelerator/issues/907)). Connected projects and model deployments** (needs-approval: RBAC)
- **Goal:** The operator lists additional Foundry projects in tfvars. Terraform grants the Lab MI **Foundry User** on each, and nothing broader. Configure gets a project picker and lists model deployments so a raw-model baseline arm can be added.
- **Files:** `workbench/infra/main.tf` and `variables.tf` (`connected_foundry_projects` list, `for_each` role assignments, private endpoint DNS check), `foundry_gateway.py` (per-project clients), `lab_settings.py`, FE Connect step, `docs/permissions.md` and `docs/private-deployment.md`.
- **Backend / FE / infra:** yes / yes / **yes (RBAC, private-endpoint reachability)**. **Tests:** Terraform `tftest` for role scope; gateway multi-client tests. **Depends on:** S1, S7. **Risk:** medium (cross-VNet private DNS for other projects). **Size:** M–L.

### Phase 3: Regression and enterprise depth

**S12 ([#908](https://github.com/michael-rechani/foundry-agent-accelerator/issues/908)). Delegated discovery (user-scoped, OBO)** (needs-approval: app registration and identity)
- **Goal:** List *only* the projects, agents and deployments the signed-in user is authorized for, and invoke with the user's delegated token, so the Lab can never exceed the user's own rights. Uses an Entra app with `https://ai.azure.com/.default` and ARM `user_impersonation`, with **MI as federated credential** (no secret). Falls back to S11's connected list when Entra is off.
- **Files:** `workbench/entra_auth.py`, a new `delegated_credentials.py`, `workbench/infra/entra-auth.tf` (token store or MSAL decision, FIC), `foundry_gateway.py`, docs `permissions.md`, `threat-model.md`.
- **Backend / infra.** FE is a small change to Connect. **Risk:** high (token handling and consent, threat-model update). **Size:** L. **Depends on:** S11.

**S13 ([#909](https://github.com/michael-rechani/foundry-agent-accelerator/issues/909)). Failure heatmap and drill-down**: the case × config/repeat heatmap is coloured by outcome with filters by category and error type. Drill-down shows check results, latency, tokens and tool calls. Answer text appears only with an **opt-in, owner-only, in-memory, TTL ≤ 24 h** retention switch that is off by default. FE + backend. Depends on S4, S10. Size M–L.

**S14 ([#910](https://github.com/michael-rechani/foundry-agent-accelerator/issues/910)). Datasets and suites**: CSV/JSONL import with column mapping and preview, multi-turn cases, check types (answer present / regex / must-not / evaluator). **Opt-in** saved suites in Cosmos, shared across the Lab behind Entra sign-in (only a suite's creator can change or delete it), TTL configurable, versioned suite fingerprint stored so Trends can compare. Needs a Terraform setting for TTL but no new resources. Depends on S2, S7. Size L.

**S15 ([#911](https://github.com/michael-rechani/foundry-agent-accelerator/issues/911)). Regression**: pin a baseline run per suite and agent, then compare the latest versions against it. Scheduled checks reuse Foundry continuous-eval rules (`continuous_evaluation.py`) where the target qualifies. Trends gains a per-suite line with a baseline band. Depends on S10, S14. Size M–L.

The initial slice adds browser-local baseline pins in Compare and an offline
CLI gate. The Trends band and approved continuous evaluation remain follow-ups
tracked in #911.

**S16 ([#912](https://github.com/michael-rechani/foundry-agent-accelerator/issues/912)). AI-generated cases with approval**: generate candidate cases from the agent's instructions and tools by reusing `workbench/draft_cases.py` and `draft_revision.py`. Each case shows a reason, needs per-case approve/edit/reject, and generation spend is labeled. Depends on S14. Size M. **Built** (off by default behind `benchmark_drafting_enabled`): one billable model call, through the existing case-writer route, reuses the `draft_cases.py` case writer and `draft_revision.py`'s test-fact rule; only approved questions save as a suite version. Drafting spend is its own line, reserved at its worst case and settled on the server against each person's daily drafting allowance. See [Drafted questions with approval](lab-evaluations.md#drafted-questions-with-approval). Live check awaits approval.

**S17 ([#896](https://github.com/michael-rechani/foundry-agent-accelerator/issues/896)). Customer endpoint adapter ([#896](https://github.com/michael-rechani/foundry-agent-accelerator/issues/896))** (needs-approval): a Responses-compatible HTTPS `TargetAdapter` with runtime-supplied, destination-scoped credentials, a destination allowlist, and no Foundry token forwarding. Depends on S2. Size M–L.

**S18 ([#913](https://github.com/michael-rechani/foundry-agent-accelerator/issues/913)). Presentation mode and Improve hand-off**: a benchmark presentation view (large type, redaction on, hidden IDs, step-through of scorecard → compare → heatmap). "Improve" turns failed cases into an optimization dataset (`optimizer_dataset.py`) and opens the design loop with the failures attached. Depends on S10, S13. Size M.

In the Lab, open a finished run or recorded scorecard and select **Presenter
view**. Use Left and Right Arrow to move between slides and Escape to exit.
The briefing hides identifiers and free text, distinguishes measured results
from estimates, and treats Quick Check as indicative, not a release decision.
**Improve** carries only findings supported by the selected report into the
Agent Designer. It lists each case and repeat that did not pass, with the check
it failed, and links it to its cell in the Analyze heatmap. For a failed
**Answer contains** check, it shows the words not found when this tab knows them:
from questions typed here, or from the saved suite version the run asked (read
again from the Lab, never from the report). For custom checks started in this tab, you can explicitly
download optimizer JSONL for checked failures that have an expected point.
That file contains the submitted questions; it is not saved or sent anywhere
by the Lab. Saved reports cannot recover question text. This workflow is not
part of the public, recorded tour.

### Order, parallelism and gates

```
Gate: integrity session fixes ──┐        PRs [#882](https://github.com/michael-rechani/foundry-agent-accelerator/issues/882)/#883/#885 merged ─┐
                                ▼                                   ▼
S1 ──► S2 ──┬──► S5 (CLI, evaluations/ only)          [parallel with S3/S4]
            ├──► S3 ──► S6 ──► S7 ──► S10 ──► S13 ──► S18
            ├──► S4 ───────────────┘ (S10 needs S4)
            ├──► S8, S9 (after S3; backend parallel, FE parts serialize after S7)
            └──► S17 (any time after S2, approval-gated)
S11 (after S1+S7) ──► S12        S14 (after S2+S7) ──► S15, S16
```

| Can run in parallel without file conflicts | Why |
|---|---|
| S5 ‖ S3 ‖ S4 (backend part) | S5 touches only `evaluations/experiments.py` and examples. S3 owns the schema and renderer. S4 owns the run store and SSE. Agree the `benchmark_core` sub-module owner per slice (`report/` vs `run/` vs `cli`). |
| S8 ‖ S9 backend | Separate core modules (`evaluators.py` vs `adapters/stats`). Their FE tiles serialize. |
| S11 infra ‖ S10 | Terraform vs `benchmarks/compare/**`. Conflicts only in the Connect step, so land S11's FE after S10. |
| S17 ‖ anything after S2 | New adapter file only. |
| **Not parallel** | S1 → S2 → S4 (all rewrite `lab_evaluations.py`). All FE slices touching `ChatWorkspace.tsx`, `navigation.ts`, `EvaluateAgentView.tsx` or tour fixtures (S1, S4-FE, S6, S7, S10) should go **one at a time**. Each one republishes the Pages tour. |

| Slice | FE (Pages republish) | Azure RBAC/infra | Approval needed | Size | Risk |
|---|---|---|---|---|---|
| S1 ([#895](https://github.com/michael-rechani/foundry-agent-accelerator/issues/895)) | yes (small) | no | live smoke only | M | low–med |
| S2 ([#899](https://github.com/michael-rechani/foundry-agent-accelerator/issues/899)) | no | Dockerfile only | no | L | med–high |
| S3 ([#900](https://github.com/michael-rechani/foundry-agent-accelerator/issues/900)) | yes | no | no | M | med |
| S4 ([#901](https://github.com/michael-rechani/foundry-agent-accelerator/issues/901)) | yes | no (reuse container) | no | L | med |
| S5 ([#902](https://github.com/michael-rechani/foundry-agent-accelerator/issues/902)) | no | no | live run only | S–M | low |
| S6 ([#903](https://github.com/michael-rechani/foundry-agent-accelerator/issues/903)) | yes | no | no | M | low |
| S7 ([#904](https://github.com/michael-rechani/foundry-agent-accelerator/issues/904)) | yes (large) | no | no | L | med |
| S8 ([#905](https://github.com/michael-rechani/foundry-agent-accelerator/issues/905)) | yes | maybe | yes (evaluator spend) | L | med |
| S9 ([#906](https://github.com/michael-rechani/foundry-agent-accelerator/issues/906)) | yes | no | no | M | low–med |
| S10 ([#897](https://github.com/michael-rechani/foundry-agent-accelerator/issues/897)) | yes | no | live run only | L | med |
| S11 ([#907](https://github.com/michael-rechani/foundry-agent-accelerator/issues/907)) | yes | **yes** | **yes** | M–L | med |
| S12 ([#908](https://github.com/michael-rechani/foundry-agent-accelerator/issues/908)) | small | **yes** | **yes** | L | high |
| S13 ([#909](https://github.com/michael-rechani/foundry-agent-accelerator/issues/909)) | yes | no | no | M–L | med |
| S14 ([#910](https://github.com/michael-rechani/foundry-agent-accelerator/issues/910)) | yes | TTL setting | shared data | L | med |
| S15 ([#911](https://github.com/michael-rechani/foundry-agent-accelerator/issues/911)) | yes | no | yes (continuous eval spend) | M–L | med |
| S16 ([#912](https://github.com/michael-rechani/foundry-agent-accelerator/issues/912)) | yes | no | yes (generation spend) | M | low–med |
| S17 ([#896](https://github.com/michael-rechani/foundry-agent-accelerator/issues/896)) | small | maybe (networking) | **yes** | M–L | med–high |
| S18 ([#913](https://github.com/michael-rechani/foundry-agent-accelerator/issues/913)) | yes | no | no | M | low |

**Why S1 first:** it's the smallest change that exercises the core flow: select an existing Foundry agent and get a Quick Check result. It needs no new RBAC, no infrastructure and no new public surface, and it reuses the existing cap, budget, no-text and scorecard machinery. It also gives S2 a concrete third target type to design the shared `TargetAdapter` around. Use the indicative label until S3 lands.

---

## 5. UX direction

**Identity.** Keep the existing theme system (light/dark, accents) and an evidence-led voice. Aim for Fluent-level clarity (plain labels, consistent density), Linear-level polish (fast transitions, keyboard-first: `⌘K` to pick an agent, `R` to run, `C` to compare) and Grafana-level depth (drill from any number to the cases behind it). The look should stay original: data-ink-first cards, a single accent for "this run", neutral grays for baselines, and semantic color only for pass/fail/blocked/unavailable with icons, never color alone.

**Information architecture.**
- Primary nav: **Benchmarks** (default landing when enabled) · **Agents** (Library, Build, Published) · **Chat** · **Voice** · **Architecture** · Developer tools (collapsed).
- Benchmarks sub-nav: **Overview** · **New run** · **Results** · **Compare** · **History** · **Suites** · **Pricing**.

**Landing (Benchmarks overview).** It answers "what is the state of my agents?":
1. A "Start a Quick Check" hero with an inline agent picker. One click gets you to Configure.
2. Recent runs as cards with a pass-rate ring, p95 latency, cost per success, provenance badges, and a delta vs that agent's baseline.
3. "Needs attention": regressions, interrupted runs, unavailable evaluator evidence.
4. An empty state that explains the three levels (Quick Check / Benchmark / Regression) in one line each, with cost expectations.

**Guided flow** (persistent stepper with a "what is this · why it matters · what next" strip on every screen):
1. **Connect**: project picker (S11+) → agent list with name, kind (prompt/hosted), latest version, model, last benchmarked. A version dropdown. An access-denied state names the missing role.
2. **Configure**: level toggle (Quick Check / Benchmark), questions (type, paste, import CSV, saved suite, ✨ generate → approve), check type per case, repeats, evaluators (each with "needs: context / tool calls"), and a live plan panel: calls, likely and worst-case $, cap, and what will be *unavailable* for this target.
3. **Run**: a case strip (one cell per case × repeat filling in live), elapsed time and ETA, a spend meter against the cap, a live error-type counter, and Stop. Leaving the page is safe because the run is durable.
4. **Analyze**: scorecard header (level-aware sentence; no ship claim at Quick Check), KPI tiles (quality, latency p50/p95/TTFT, cost per success, reliability) each with a provenance badge, failure heatmap, and the case drill-down drawer.
5. **Compare**: 2–4 columns, a baseline selector, delta chips with interval and an "inconclusive" chip, the trade-off scatter (x = p95 latency, y = quality, bubble = cost per success), and a per-category bar.
6. **Improve**: the failing-case list turns into "Create optimization dataset", "Open in design loop" or "Re-run on new version". Export and Present are always in the header.

**Key visualizations:** pass-rate ring with an n-label (always show n), latency strip (p50/p95/p99 ticks), trade-off scatter, case × config heatmap, baseline delta chips, cost waterfall (agent calls / evaluator / unknown-estimate), and a trend line with a baseline band. All hand-built SVG in a shared `charts/` kit with `<title>` and a tabular fallback for screen readers.

**States:** skeletons per card, specific error copy (`no_list_price` → "This model has no list price, so the cap can't be enforced. Pick a priced model or ask your admin."), and a disabled-feature state that names the setting and who can change it.

**Presentation mode:** a 16:9 layout with large type, redaction on, IDs hidden, and arrow keys to step through Overview → Scorecard → Compare → Heatmap. Same data, no extra calls.
