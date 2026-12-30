<a id="validate-your-ai-use-case-in-foundry"></a>
<a id="foundry-agent-lab"></a>
<a id="foundry-agent-accelerator"></a>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-header-dark.svg">
  <img src="docs/images/readme-header.svg" alt="Foundry Agent Accelerator. Built on Microsoft Foundry." width="400">
</picture>

# Know which AI agent to ship, and why.

The **Foundry Agent Lab** runs in your own Azure subscription. Connect your
agents, run the same tests, and compare results, cost and time. See what got
worse, change the agent, and test again. It's part of **Foundry Agent
Accelerator**. This is not an official Microsoft product or production software.

[![Try the demo in your browser](https://img.shields.io/badge/Try_the_demo-in_your_browser-0078d4?style=for-the-badge)](https://michael-rechani.github.io/foundry-agent-accelerator/lab-tour/)

The demo is a public tour with sample data and recorded replies. It needs no
sign-in and calls no model.

<a href="docs/images/screenshots/lab-benchmarks-overview-dark.png"><img alt="The Lab's Benchmarks overview, showing the steps from connecting an agent to comparing and improving it, and a Get started checklist." src="docs/images/screenshots/lab-benchmarks-overview-dark.png"></a>

*The Lab's Benchmarks overview, captured with sample data.*

## Three steps

1. **Connect.** Pick agents in your Microsoft Foundry project, or start from a
   sample agent.
2. **Test.** Save your questions as a suite and run a Benchmark. Each question
   is asked 3 to 5 times.
3. **Compare and improve.** Put 2 to 4 saved runs side by side. Check pass rate,
   reply time and estimated cost. Open the cases that changed, revise the agent,
   and run again.

Saved suites and saved runs are off by default.
[Turn on comparisons](docs/zero-to-first-reply.md#8-run-your-first-comparison)
before you compare your own agents.

## One recorded result

A support agent on two model setups, recorded 2026-12-28:

| Model setup | Tests passed | Cost per 100 conversations | Median reply time |
| --- | ---: | ---: | ---: |
| Model Router | 25 of 25 | $0.19 | 7.7 s |
| GPT-5.1 | 25 of 25 | $3.23 | 21.2 s |

What this shows, and what it doesn't
([full report](evaluations/experiments/reports/router-pin-706-customer-support-escalation.json)):

- It's the same agent on two model setups: 5 tests, 5 repeats each.
- The checks are fixed rules. No AI judged the answers.
- The sample is small. It's one task, not a ranking of models.
- Costs use list prices and leave out Azure hosting.
- Reply time is model request time measured on the machine that ran the test.
- In this run, the router picked `gpt-5.6-luna` for every answer. It can pick
  differently next time.

## Who it's for

- Teams choosing between agent versions, instructions or models before a
  rollout.
- Microsoft field teams and customers who want to run a workshop or a proof of
  concept in the customer's own subscription.
- Developers who want sample agents and Terraform for a private Foundry setup.

<a id="quick-start"></a>

## Deploy to Azure

> [!IMPORTANT]
> Azure resources, model calls and hosted agents incur charges. Get cost
> approval first, and read every Terraform plan before you apply it.

You need an Azure subscription, deployment roles, model quota, Microsoft Entra
rights to register a sign-in app, and a private host.
[Zero to first reply and first comparison](docs/zero-to-first-reply.md) walks
through it. The [runbook](docs/lab-deployment.md) has the commands.

To compare your own agents, set these in the Lab's Terraform
(`workbench/infra`) after the first deployment, then apply again. Entra sign-in
(`entra_auth_enabled`) is already on by default and must stay on.

```hcl
lab_evaluations_enabled                = true # allow billable runs
lab_evaluation_durable_storage_enabled = true # keep saved runs, about $23 a month
benchmark_suites_enabled               = true # save your questions as suites
lab_evaluation_cap_usd                 = 10   # most one run may cost; default is 1
```

## What it costs

A default install is about **$345 to $430 a month** with light use, of which
$320 to $365 is always on (measured in December 2026, West US 3, list prices).
See [what the Lab costs](docs/costs.md).

<a id="engagement-scope"></a>
<a id="production-considerations"></a>

## Scope and limitations

- **A sample, not production software or an official Microsoft product.** It's
  built for demos, workshops and technical checks.
- **Sample agents don't touch customer systems.** They use example records and
  read-only tools. A person decides every outcome.
- **A comparison is evidence, not proof.** It covers the questions, versions and
  settings of that run. Fixed checks can't judge every kind of answer.
- **Cost figures are list-price estimates**, not your bill.
- **Fresh installs haven't been rehearsed end to end** on a new subscription
  ([#731](https://github.com/michael-rechani/foundry-agent-accelerator/issues/731)).
- **Desktop only.** Phones and narrow windows aren't supported.
- **Prompt protections have gaps.** The document shield doesn't cover every
  hosted-agent or retrieval path. See the [governance map](docs/governance.md)
  and [threat model](docs/threat-model.md).

## Learn more

| I want to… | Start here |
| --- | --- |
| Try it on my computer or in Codespaces | [Local preview](workbench/README.md#local-development): `python scripts/start_local_preview.py`, no Azure needed |
| Compare from the command line | [Experiments](docs/experiments.md) |
| Build an agent | [Start from a template](docs/build-an-agent.md) |
| See the sample agents | [Use-case library](docs/use-case-library.md) |
| See how it runs in Azure | [Architecture explorer](https://michael-rechani.github.io/foundry-agent-accelerator/architecture/) and [architecture guide](docs/architecture.md) |
| Present a demo | [Demo guide](docs/demos.md) |
| Find everything else | [Documentation index](docs/README.md) |

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/michael-rechani/foundry-agent-accelerator)

<a id="validation"></a>

## Automated checks

[![Validate](https://github.com/michael-rechani/foundry-agent-accelerator/actions/workflows/validate.yml/badge.svg)](https://github.com/michael-rechani/foundry-agent-accelerator/actions/workflows/validate.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/michael-rechani/foundry-agent-accelerator/badge)](https://scorecard.dev/viewer/?uri=github.com/michael-rechani/foundry-agent-accelerator)
[![Latest release](https://img.shields.io/github/v/release/michael-rechani/foundry-agent-accelerator)](https://github.com/michael-rechani/foundry-agent-accelerator/releases/latest)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

The [Validate workflow](.github/workflows/validate.yml) checks links, diagrams,
code, Terraform and desktop browser tests. Docs-only pull requests skip the
slower jobs. It doesn't deploy to Azure or call a live model. See
[Contributing](CONTRIBUTING.md) to run the checks yourself.

## License and sharing

Released under the [MIT License](LICENSE). See [Contributing](CONTRIBUTING.md),
[Code of Conduct](CODE_OF_CONDUCT.md), [Security](SECURITY.md),
[Changelog](CHANGELOG.md), [Releases](https://github.com/michael-rechani/foundry-agent-accelerator/releases),
[Issues](https://github.com/michael-rechani/foundry-agent-accelerator/issues),
[Good first issues](https://github.com/michael-rechani/foundry-agent-accelerator/labels/good%20first%20issue),
[Discussions](https://github.com/michael-rechani/foundry-agent-accelerator/discussions)
and [Cite](CITATION.cff).
