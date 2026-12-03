# Offline tests for the shared management NAT gateway policy module consumed by
# terraform/jumpbox.tf. Targeting ./modules/management-nat-gateway lets native
# `terraform -chdir=terraform test` run cleanly in Terraform 1.16.4 despite the
# upstream `mock_provider` limitation with ephemeral resources in the root module.

run "default_zero_public_ip_zero_nat_zero_jumpbox" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  assert {
    condition = (
      output.management_network_enabled == true &&
      output.management_nat_gateway_enabled == false &&
      output.public_ip_count == 0 &&
      output.nat_gateway_count == 0 &&
      output.nat_gateway_public_ip_association_count == 0 &&
      output.jumpbox_subnet_nat_association_count == 0 &&
      output.jumpbox_vm_count == 0 &&
      output.jumpbox_nic_count == 0 &&
      output.jumpbox_admin_secret_count == 0 &&
      output.management_nat_gateway_name == null
    )
    error_message = "Default configuration must create zero public IPs, zero NAT gateways, zero jumpbox VMs, and output management_nat_gateway_name = null."
  }
}

run "reject_zero_jumpbox_nat_without_egress_approval" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  variables {
    enable_management_nat_gateway = true
  }

  expect_failures = [var.approve_management_egress_public_ip]
}

run "reject_zero_jumpbox_nat_without_management_network" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  variables {
    enable_management_network           = false
    enable_management_nat_gateway       = true
    approve_management_egress_public_ip = true
  }

  expect_failures = [var.enable_management_nat_gateway]
}

run "zero_jumpbox_nat_opt_in_with_approval" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  variables {
    enable_management_nat_gateway       = true
    approve_management_egress_public_ip = true
  }

  assert {
    condition = (
      output.management_nat_gateway_enabled == true &&
      output.public_ip_count == 1 &&
      output.public_ip_name == "pip-jumpbox-egress-aifnd-dev" &&
      output.nat_gateway_count == 1 &&
      output.nat_gateway_name == "nat-jumpbox-aifnd-dev" &&
      output.nat_gateway_public_ip_association_count == 1 &&
      output.management_nat_gateway_name == "nat-jumpbox-aifnd-dev"
    )
    error_message = "Approved zero-jumpbox NAT opt-in must provision pip-jumpbox-egress-<base>-<env> and nat-jumpbox-<base>-<env> and export management_nat_gateway_name."
  }

  assert {
    condition = (
      output.jumpbox_subnet_nat_association_count == 0 &&
      output.jumpbox_enabled == false &&
      output.jumpbox_vm_count == 0 &&
      output.jumpbox_nic_count == 0 &&
      output.jumpbox_admin_secret_enabled == false &&
      output.jumpbox_admin_secret_count == 0
    )
    error_message = "Zero-jumpbox NAT opt-in must create zero Windows jumpbox VMs, NICs, admin secrets, and snet-jumpbox NAT associations."
  }
}

run "zero_jumpbox_nat_opt_in_accepts_legacy_jumpbox_egress_approval" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  variables {
    enable_management_nat_gateway    = true
    approve_jumpbox_egress_public_ip = true
  }

  assert {
    condition = (
      output.public_ip_count == 1 &&
      output.nat_gateway_count == 1 &&
      output.nat_gateway_public_ip_association_count == 1 &&
      output.jumpbox_vm_count == 0 &&
      output.jumpbox_nic_count == 0 &&
      output.jumpbox_admin_secret_count == 0 &&
      output.management_nat_gateway_name == "nat-jumpbox-aifnd-dev"
    )
    error_message = "Legacy approve_jumpbox_egress_public_ip = true must remain accepted for zero-jumpbox NAT opt-in."
  }
}

run "zero_jumpbox_nat_opt_in_allowed_when_apim_enables_management_network" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  variables {
    enable_management_network           = false
    enable_api_management               = true
    enable_management_nat_gateway       = true
    approve_management_egress_public_ip = true
  }

  assert {
    condition = (
      output.management_network_enabled == true &&
      output.nat_gateway_count == 1 &&
      output.jumpbox_vm_count == 0 &&
      output.management_nat_gateway_name == "nat-jumpbox-aifnd-dev"
    )
    error_message = "APIM enables the management VNet, so enable_management_nat_gateway must succeed with explicit egress approval."
  }
}

run "existing_jumpbox_with_legacy_approvals_unchanged" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  variables {
    enable_jumpbox                   = true
    approve_jumpbox_egress_public_ip = true
    approve_jumpbox_admin_account    = true
    jumpbox_has_admin_secret         = true
  }

  assert {
    condition = (
      output.management_nat_gateway_enabled == true &&
      output.public_ip_count == 1 &&
      output.public_ip_name == "pip-jumpbox-egress-aifnd-dev" &&
      output.nat_gateway_count == 1 &&
      output.nat_gateway_name == "nat-jumpbox-aifnd-dev" &&
      output.nat_gateway_public_ip_association_count == 1 &&
      output.jumpbox_subnet_nat_association_count == 1 &&
      output.jumpbox_enabled == true &&
      output.jumpbox_vm_count == 1 &&
      output.jumpbox_nic_count == 1 &&
      output.jumpbox_admin_secret_count == 1 &&
      output.management_nat_gateway_name == "nat-jumpbox-aifnd-dev"
    )
    error_message = "enable_jumpbox = true with existing approvals must preserve every NAT gateway, public IP, snet-jumpbox association, and VM count identically."
  }
}

run "reject_jumpbox_without_egress_approval" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  variables {
    enable_jumpbox                = true
    approve_jumpbox_admin_account = true
    jumpbox_has_existing_os_disk  = true
  }

  expect_failures = [var.approve_jumpbox_egress_public_ip]
}

run "reject_jumpbox_without_admin_approval" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  variables {
    enable_jumpbox                   = true
    approve_jumpbox_egress_public_ip = true
    jumpbox_has_existing_os_disk     = true
  }

  expect_failures = [var.approve_jumpbox_admin_account]
}

run "reject_jumpbox_without_secret_or_existing_disk" {
  command = plan

  module {
    source = "./modules/management-nat-gateway"
  }

  variables {
    enable_jumpbox                   = true
    approve_jumpbox_egress_public_ip = true
    approve_jumpbox_admin_account    = true
  }

  expect_failures = [var.enable_jumpbox]
}
