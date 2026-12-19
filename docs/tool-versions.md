# Tool versions and upgrades

[Home](../README.md) / [Docs](README.md) / Tool versions

Check only the tools your task needs. Reading docs, preparing sample inputs,
and running mocked tests need no Azure sign-in or Microsoft Entra setup, and
local tests don't need `azd`.

## Baseline

| Tool | Repository baseline | When you need it |
| --- | --- | --- |
| Terraform | 1.16.4 or a later **1.16 patch**, not 1.17 | Infrastructure and configuration validation. Each root's `required_version` enforces `~> 1.16.4`, and CI uses 1.16.4. Provider lockfiles are generated locally and ignored, not committed. |
| Python | 3.14 | Backend, hosted agents, and offline Python tests. Create a virtual environment with that interpreter, then install the task's `requirements*.txt`. Evaluation dependencies use a separate environment. |
| Node.js | 24. CI uses **24.21.0**; the image build uses **24.23.0** | Lab frontend only. Run `npm ci` against [`package-lock.json`](../workbench/frontend/package-lock.json), not an unpinned install. |
| PowerShell | 7 (`pwsh`), no patch pinned | Repository `.ps1` helpers and artwork generation. Windows PowerShell 5.1 isn't the CI shell. |
| Azure CLI | No minimum pinned | Azure sign-in and the documented operator and build helpers. Not needed for offline unit or browser tests. Use an organization-approved current release. |
| Docker | No engine version pinned. Linux `amd64` builds | The local path in [`workbench/scripts/build.ps1`](../workbench/scripts/build.ps1), not ordinary UI or Python tests. The Dockerfile pins base images by digest. |

## Check your tools

Run `terraform version`, `python --version`, `node --version`,
`$PSVersionTable.PSVersion` and, when you need them, `az version` and
`docker version`. A full executable path avoids a stale Windows PATH or a
different Python. Python Terraform test suites honor `TERRAFORM_BIN`, and
PowerShell helpers accept `-TerraformCommand`.

Don't lower a pin to make an older local tool pass.

## Install Terraform 1.16

`winget install Hashicorp.Terraform` now installs 1.17.x, which fails the
`~> 1.16.4` pin. Install a 1.16 release from `releases.hashicorp.com` instead,
and check its SHA256 checksum before you use it. This example uses Windows
PowerShell 7. Pick any 1.16 patch from 1.16.4 up.

```powershell
$version = '1.16.4'
$zip = "terraform_${version}_windows_amd64.zip"
$base = "https://releases.hashicorp.com/terraform/$version"
Invoke-WebRequest "$base/$zip" -OutFile $zip
Invoke-WebRequest "$base/terraform_${version}_SHA256SUMS" -OutFile "terraform_${version}_SHA256SUMS"

$expected = ((Get-Content "terraform_${version}_SHA256SUMS" | Where-Object { $_ -like "*  $zip" }) -split '\s+')[0]
$actual = (Get-FileHash $zip -Algorithm SHA256).Hash
if (-not $expected -or $actual -ne $expected) { throw 'Checksum does not match. Do not use this file.' }

Expand-Archive $zip -DestinationPath '<folder-for-terraform-1.16>'
```

Stop if the check fails and download again. HashiCorp also publishes a signature
for the checksum file (`terraform_<version>_SHA256SUMS.sig`) if you want to
verify that too.

Then put that folder first on your `PATH`, or remove the 1.17 install. You can
also pass its full path (`TERRAFORM_BIN`, or `-TerraformCommand` on the
PowerShell helpers). Run `terraform version` and confirm it shows 1.16.x.

## Upgrade

After pulling an update:

1. Recreate or update the affected Python environment.
2. Rerun `npm ci` when the frontend lock changes.
3. Initialize each Terraform root. Without a local lockfile, provider versions
   are selected from its declared constraints. Use `init -upgrade` only for an
   intentional, reviewed provider or module update.
4. Review SDK and API compatibility, lockfile and image-digest changes, and the
   [automated checks](../README.md#automated-checks) together.

A package-mirror 404 or TLS failure is an installation problem, not a reason to
rewrite the lockfile. Use an approved source or exact-pin CI, and disclose any
local version differences.

Passing offline checks isn't a deployment acceptance test. A private rollout or
billable live check still needs separate approval.

For version, import, and dependency-install failures, see
[tools and dependencies troubleshooting](lab-diagnostics.md#tools-and-dependencies).
