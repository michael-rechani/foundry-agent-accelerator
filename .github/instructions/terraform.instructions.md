---
applyTo: "**/*.tf,**/*.tftest.hcl"
---

# Terraform instructions

- **Toolchain & modules:** Target Terraform `~> 1.16.4` and prefer Azure Verified Modules (AVM) where an official module covers the resource.
- **Private by default:** Never enable public network access, public IP addresses, public ingress, firewall openings, IP allow rules, anonymous/shared-key access, or admin users unless gated behind an explicit opt-in approval variable and explicitly approved by the user.
- **State and identity:** Preserve existing resource addresses and Terraform state ownership; avoid introducing non-runner write access to remote state.
- **Validation commands** (run per touched Terraform root/module):
  - `terraform fmt -check -recursive`
  - `terraform validate`
  - `terraform test`
