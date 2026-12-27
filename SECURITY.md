# Security policy

Foundry Agent Accelerator is a sample, not an official Microsoft product. It has
no support agreement or response-time commitment, but we welcome security
reports and handle them as a priority.

## Supported versions

Only the latest commit on `main` receives fixes. Redeploy from `main` to pick
them up.

## Report a vulnerability

Report privately. Don't open an issue, pull request, or discussion for a
suspected vulnerability.

- **In this repository's code, infrastructure, or workflows:** use
  [private vulnerability reporting](https://github.com/michael-rechani/foundry-agent-accelerator/security/advisories/new)
  to reach the repository owner, [@michael-rechani](https://github.com/michael-rechani).
- **In Microsoft Foundry, Azure, or a Microsoft SDK:** report it to the
  [Microsoft Security Response Center (MSRC)](https://msrc.microsoft.com/create-report).

Include as much of the following as you can:

- The affected file, component, or Terraform root.
- Steps to reproduce, using example data only.
- The impact you expect, such as data exposure or privilege escalation.
- Any suggested fix or mitigation.

Don't include real credentials, customer data, or personal information in a
report.

## Exposed credentials

If a credential reaches source control, a log, or a chat, rotate it first.
Rewriting history doesn't revoke a value that was already pushed. Then follow
[Credentials and protected state](docs/credentials.md).

## Known limitations

These documented design limits aren't vulnerabilities on their own:

- By default (`entra_auth_enabled = false`), the Lab has no sign-in and the
  private network controls access; everyone with network access shares the same
  saved records. Opt-in
  [Microsoft Entra sign-in](docs/agent-creation.md#microsoft-entra-sign-in-opt-in)
  adds per-user sign-in, creator allowlists, and owner-scoped saved history
  while keeping created-agent setups shared.
- Template lookup tools return built-in, read-only example records.

See the [agent governance and risk map](docs/governance.md) for the full list
of controls, gaps, and limitations.

This is a sample with known security gaps, listed with their recommended
controls in the [threat model](docs/threat-model.md). Read it before you put
real data, real users, or a production budget on a Lab. Those documented gaps
aren't vulnerabilities on their own, but a way to exploit one that the threat
model doesn't describe is worth a private report.

Anything that lets someone reach the Lab or its data from outside the approved
private network, or obtain credentials or elevated Azure access, is in scope.
See [Scope and limitations](README.md#scope-and-limitations) and the
[trust boundaries](docs/architecture.md#trust-boundaries).
