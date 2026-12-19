# Offline tests for the opt-in subnet network security groups consumed by
# terraform/hardening.tf. Targeting ./modules/subnet-nsgs lets native
# `terraform -chdir=terraform test` run despite the `mock_provider` limitation
# with ephemeral resources in the root module.

mock_provider "azurerm" {}

variables {
  name_suffix         = "aifnd-dev"
  resource_group_name = "rg-aifnd-dev"
  location            = "westus3"
}

run "default_creates_nothing" {
  command = plan

  module {
    source = "./modules/subnet-nsgs"
  }

  assert {
    condition = (
      output.nsg_count == 0 &&
      output.association_count == 0 &&
      output.private_endpoints_nsg_id == null &&
      output.agent_services_nsg_id == null &&
      output.jumpbox_nsg_id == null
    )
    error_message = "With every option off, no network security group or association may be planned, so an existing deployment is unchanged."
  }
}

run "private_endpoints_nsg_allows_vnet_tcp_and_denies_the_rest" {
  command = plan

  module {
    source = "./modules/subnet-nsgs"
  }

  variables {
    enable_private_endpoints_nsg = true
    private_endpoints_subnet_id  = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/virtualNetworks/vnet/subnets/snet-private-endpoints"
  }

  assert {
    condition = (
      output.nsg_count == 1 &&
      output.association_count == 1 &&
      azurerm_network_security_group.private_endpoints[0].name == "nsg-private-endpoints-aifnd-dev" &&
      length(azurerm_network_security_group.private_endpoints[0].security_rule) == 3 &&
      length(azurerm_network_security_group.agent_services) == 0 &&
      length(azurerm_network_security_group.jumpbox) == 0
    )
    error_message = "Only the private endpoint network security group may be planned, with an allow rule plus two deny rules."
  }

  assert {
    condition = (
      one([for r in azurerm_network_security_group.private_endpoints[0].security_rule : r if r.name == "AllowVirtualNetworkTcpInbound"]).source_address_prefix == "VirtualNetwork" &&
      one([for r in azurerm_network_security_group.private_endpoints[0].security_rule : r if r.name == "AllowVirtualNetworkTcpInbound"]).protocol == "Tcp" &&
      one([for r in azurerm_network_security_group.private_endpoints[0].security_rule : r if r.name == "DenyInternetInbound"]).source_address_prefix == "Internet" &&
      one([for r in azurerm_network_security_group.private_endpoints[0].security_rule : r if r.name == "DenyAllInbound"]).access == "Deny"
    )
    error_message = "Private endpoints must accept only virtual-network TCP and must deny internet and all other inbound traffic."
  }
}

run "agent_services_nsg_only_denies_internet_inbound" {
  command = plan

  module {
    source = "./modules/subnet-nsgs"
  }

  variables {
    enable_agent_services_nsg = true
    agent_services_subnet_id  = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/virtualNetworks/vnet/subnets/snet-agent-services"
  }

  assert {
    condition = (
      output.nsg_count == 1 &&
      azurerm_network_security_group.agent_services[0].name == "nsg-agent-services-aifnd-dev" &&
      length(azurerm_network_security_group.agent_services[0].security_rule) == 1 &&
      one(azurerm_network_security_group.agent_services[0].security_rule).direction == "Inbound" &&
      one(azurerm_network_security_group.agent_services[0].security_rule).source_address_prefix == "Internet" &&
      one(azurerm_network_security_group.agent_services[0].security_rule).access == "Deny"
    )
    error_message = "The delegated agent subnet must only get an inbound deny from the internet and no outbound rules."
  }
}

run "jumpbox_nsg_scopes_remote_management" {
  command = plan

  module {
    source = "./modules/subnet-nsgs"
  }

  variables {
    enable_jumpbox_nsg                    = true
    jumpbox_location                      = "westus3"
    jumpbox_subnet_id                     = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/virtualNetworks/vnet/subnets/snet-jumpbox"
    jumpbox_subnet_address_prefixes       = ["10.43.0.0/24"]
    jumpbox_virtual_network_address_space = ["10.43.0.0/16"]
  }

  assert {
    condition = (
      output.nsg_count == 1 &&
      azurerm_network_security_group.jumpbox[0].name == "nsg-jumpbox-aifnd-dev" &&
      one([for r in azurerm_network_security_group.jumpbox[0].security_rule : r if r.name == "AllowRdpFromManagementVnet"]).source_address_prefixes == toset(["10.43.0.0/16"]) &&
      one([for r in azurerm_network_security_group.jumpbox[0].security_rule : r if r.name == "AllowRdpFromAzurePlatform"]).source_address_prefix == "168.63.129.16" &&
      one([for r in azurerm_network_security_group.jumpbox[0].security_rule : r if r.name == "DenyInternetInbound"]).source_address_prefix == "Internet" &&
      one([for r in azurerm_network_security_group.jumpbox[0].security_rule : r if r.name == "DenyRemoteManagementInbound"]).destination_port_ranges == toset(["22", "3389", "5985", "5986"])
    )
    error_message = "The jumpbox network security group must allow RDP only from the management network and the Azure platform address, and deny internet and other remote-management traffic."
  }
}

run "jumpbox_nsg_needs_its_inputs" {
  command = plan

  module {
    source = "./modules/subnet-nsgs"
  }

  variables {
    enable_jumpbox_nsg = true
  }

  expect_failures = [var.enable_jumpbox_nsg]
}

run "private_endpoints_nsg_needs_a_subnet" {
  command = plan

  module {
    source = "./modules/subnet-nsgs"
  }

  variables {
    enable_private_endpoints_nsg = true
  }

  expect_failures = [var.enable_private_endpoints_nsg]
}
