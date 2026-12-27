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
Windows or Linux in a fresh virtual environment:

```sh
python -m pip install --require-hashes -r .github/locks/ci-python.lock
```

The lock uses platform markers for Windows-only dependencies. To refresh
hashes for the existing pins, run
`python .github/scripts/pip_locks.py --refresh-hashes .github/locks/ci-python.lock`.

## Where Python tests go

Put `test_*.py` files in the owning component's `tests/` directory rather
than beside production modules. This applies to `workbench/`, `hosted-agents/`,
`addons/`, `cost-comparison/`, `scripts/terraform/`, and `.github/scripts/`.
Run each suite separately from the repo root so the component's modules are on
the import path (replace `addons` with the component you want to test):

```sh
python -m unittest discover -s addons/tests -t addons -p 'test_*.py' -v
```

For the Workbench, use the [local development instructions](workbench/README.md#local-development);
`python -m pytest --collect-only workbench/tests` also works if pytest is installed.
The legacy tests in `evaluations/` remain next to their modules for now.

## What the maintainers check

- Template lookups stay read-only and return built-in example records.
- Resource names, catalog IDs, routes, and Terraform state ownership don't
  change without a migration note.
- New Azure resources, model calls, and cost impact are called out.
- Nothing is made publicly reachable without explicit approval.

## License

By contributing, you agree that your contribution is licensed under the
[MIT License](LICENSE).
