# Contributing

Thanks for your interest in the Foundry Agent Accelerator. It's a sample, so
changes that make it clearer, safer, or easier to deploy are the most useful.

## Before you start

- Open an issue for anything bigger than a typo or small fix, so we can agree on
  the approach first.
- Report security problems privately. See [SECURITY.md](SECURITY.md). Don't open
  an issue or pull request for them.
- Use example data only. Don't add customer, personal, or health information,
  credentials, Terraform state, saved plans, or `.tfvars` files.

## Make a change

1. Fork the repository and create a branch from `main`.
2. Keep the change focused. Update the documentation it affects.
3. Run the checks for the part you changed. The commands are in
   [Local development](workbench/README.md#local-development) for the Lab and
   [Evaluations](evaluations/README.md) for the evaluation tools. For docs,
   run `python .github/scripts/check_markdown_links.py` from the repository
   root. For diagram changes, follow the [artwork guide](docs/images/README.md).
4. Open a pull request and fill in the template. The **Validate** workflow runs
   the Python, TypeScript, Terraform, and documentation checks. They use stubbed
   service responses and don't create Azure resources, so you don't need an
   Azure subscription to contribute. See
   [Automated checks](README.md#automated-checks).

Workflows from a fork wait for a maintainer to approve them before they run.

With Python 3.14, you can install the combined CI Python dependencies on
Windows or Linux in a fresh virtual environment. This is the same hash-locked
install the **Validate** workflow and the dev container use:

```sh
python -m pip install --require-hashes -r .github/locks/pip.lock
python -m pip install --require-hashes -c hosted-agents/basic-responses-agent/requirements-deploy.txt -c hosted-agents/basic-responses-agent/requirements.txt -c workbench/agent_runtime/requirements.txt -c workbench/requirements.txt -r .github/locks/ci-python.lock
python -m pip check
```

Use this rather than an older environment you already have. Tests exercise the
real Foundry SDK objects, so an older `azure-ai-projects` or `agent-framework-*`
release can fail tests that pass in CI. For example, `azure-ai-projects` 2.6
rejects a model field that the pinned 2.12 accepts. The evaluation tools have
their own lock; install them in a separate virtual environment with
`python -m pip install --require-hashes -c evaluations/requirements.txt -r evaluations/requirements.lock`.

The lock uses platform markers for Windows-only dependencies. To refresh
hashes for the existing pins, run
`python .github/scripts/pip_locks.py --refresh-hashes .github/locks/ci-python.lock`.

### Held SDK versions

Every Python dependency is pinned to an exact version and locked with hashes.
CI and the dev container install from the locks, and `pip-audit` checks both
the combined graph and the isolated evaluation graph on every run. Some
versions are held on purpose:

- **Preview hosting packages.** `agent-framework-foundry-hosting` and
  `agent-framework-foundry-hosting-responses` are release candidates. Dependabot
  ignores them. Upgrade them by hand, together with the other `foundry-sdk`
  packages, and verify the change with a live agent deployment.
- **Packages capped by another pin.** When one package can't move until another
  allows it (for example, `opentelemetry-sdk` stays below 1.46 for
  `azure-monitor-opentelemetry-exporter`), add a Dependabot `ignore` rule that
  names the blocking package and when to remove it.
- **Major versions** are upgraded by hand.

A held version is never a reason to skip an advisory. If `pip-audit` reports
one, upgrade to a fixed release or open an issue that names the advisory, why
the version is held, and the plan to move it. Change a held SDK version in every
requirements file that pins it, refresh the affected locks, and keep CI, the
Dockerfile, the dev container, and local installs on the same lock. The dev
container base image is pinned by digest; refresh the digest by hand when the
Lab's Python image moves.

## Where Python tests go

Put `test_*.py` files in the owning component's `tests/` directory rather
than beside production modules. This applies to `workbench/`, `hosted-agents/`,
`addons/`, `cost-comparison/`, `evaluations/`, `scripts/terraform/`, and
`.github/scripts/`.
Run each suite separately from the repo root so the component's modules are on
the import path (replace `addons` with the component you want to test):

```sh
python -m unittest discover -s addons/tests -t addons -p 'test_*.py' -v
```

For the Workbench, use the [local development instructions](workbench/README.md#local-development);
`python -m pytest --collect-only workbench/tests` also works if pytest is installed.

## Add a Lab route that accepts text

Front Door's managed web firewall rules read every JSON request body. Ordinary
text, such as an apostrophe, a dollar amount or a pasted prompt, can look like
an attack and get an HTML `403` before the request reaches the Lab. When a new
`POST`, `PUT` or `PATCH` route accepts free text from a person or a model:

1. Add each free-text JSON field to `front_door_waf_excluded_json_fields` in
   [`workbench/infra/front-door.tf`](workbench/infra/front-door.tf). Use the
   dotted path with arrays left out, such as `turns.question`.
2. Declare the route and its fields in `ROUTES` in
   [`workbench/tests/test_waf_exclusions.py`](workbench/tests/test_waf_exclusions.py).
   A route without a request model exports the field paths its validator
   accepts, such as `RUN_FIELDS` in `workbench/lab_evaluations.py`. The test
   fails when a write route or an accepted field isn't declared, or when the
   two lists disagree.

Exclude free-text fields only. IDs, flags, numbers and choice values stay
inspected. See [two different 403s](docs/ingress-access.md#operate-and-recover-front-door)
for how to tell a firewall block from a Lab error.

## What the maintainers check

- Template lookups stay read-only and return built-in example records.
- Resource names, catalog IDs, routes, and Terraform state ownership don't
  change without a migration note.
- New Azure resources, model calls, and cost impact are called out.
- Nothing is made publicly reachable without explicit approval.

## License

By contributing, you agree that your contribution is licensed under the
[MIT License](LICENSE).
