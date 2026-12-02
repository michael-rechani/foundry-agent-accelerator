mock_provider "azapi" {
  mock_data "azapi_resource" {
    defaults = {
      id       = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Network/virtualNetworks/vnet-jumpbox-fixture"
      location = "northcentralus"
      output   = { location = "northcentralus" }
    }
  }
}

variables {
  subscription_id      = "11111111-2222-3333-4444-555555555555"
  resource_group_name  = "rg-fixture"
  virtual_network_name = "vnet-jumpbox-fixture"
  bastion_name         = "vnet-jumpbox-fixture-bastion"
}

run "reject_unapproved_public_ip_by_default" {
  command = plan

  expect_failures = [var.approve_bastion_public_ip]
}

run "reject_explicitly_unapproved_public_ip" {
  command = plan

  variables {
    approve_bastion_public_ip = false
  }

  expect_failures = [var.approve_bastion_public_ip]
}

run "approved_standard_bastion_plan" {
  command = plan

  variables {
    approve_bastion_public_ip = true
  }

  override_resource {
    target          = azapi_resource.subnet
    override_during = plan
    values = {
      id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Network/virtualNetworks/vnet-jumpbox-fixture/subnets/AzureBastionSubnet"
    }
  }

  override_resource {
    target          = azapi_resource.public_ip
    override_during = plan
    values = {
      id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Network/publicIPAddresses/vnet-jumpbox-fixture-bastion-pip"
    }
  }

  override_resource {
    target          = azapi_resource.bastion
    override_during = plan
    values = {
      id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Network/bastionHosts/vnet-jumpbox-fixture-bastion"
      output = {
        properties = {
          dnsName           = "bst-fixture.bastion.azure.com"
          provisioningState = "Succeeded"
        }
        sku = {
          name = "Standard"
        }
      }
    }
  }

  assert {
    condition = (
      data.azapi_resource.management_network.type == "Microsoft.Network/virtualNetworks@2025-01-01" &&
      data.azapi_resource.management_network.name == "vnet-jumpbox-fixture" &&
      data.azapi_resource.management_network.parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture" &&
      tolist(data.azapi_resource.management_network.response_export_values) == tolist(["location"])
    )
    error_message = "Bastion must read the existing management VNet in the explicit resource group without managing it."
  }

  assert {
    condition = (
      azapi_resource.subnet.type == "Microsoft.Network/virtualNetworks/subnets@2025-01-01" &&
      azapi_resource.subnet.name == "AzureBastionSubnet" &&
      azapi_resource.subnet.parent_id == data.azapi_resource.management_network.id &&
      azapi_resource.subnet.body.properties.addressPrefix == "10.43.1.0/26" &&
      length(azapi_resource.subnet.response_export_values) == 0
    )
    error_message = "Bastion must provision the dedicated AzureBastionSubnet under the existing management VNet with the default /26 range."
  }

  assert {
    condition = (
      azapi_resource.public_ip.type == "Microsoft.Network/publicIPAddresses@2025-01-01" &&
      azapi_resource.public_ip.name == "vnet-jumpbox-fixture-bastion-pip" &&
      azapi_resource.public_ip.parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture" &&
      azapi_resource.public_ip.location == "northcentralus" &&
      length(azapi_resource.public_ip.tags) == 0 &&
      azapi_resource.public_ip.body.sku.name == "Standard" &&
      azapi_resource.public_ip.body.sku.tier == "Regional" &&
      azapi_resource.public_ip.body.properties.publicIPAllocationMethod == "Static" &&
      azapi_resource.public_ip.body.properties.publicIPAddressVersion == "IPv4" &&
      azapi_resource.public_ip.body.properties.idleTimeoutInMinutes == 4 &&
      length(azapi_resource.public_ip.response_export_values) == 0
    )
    error_message = "Bastion public IP must be a Regional Standard static IPv4 address named <bastion_name>-pip in the management VNet location."
  }

  assert {
    condition = (
      azapi_resource.bastion.type == "Microsoft.Network/bastionHosts@2025-01-01" &&
      azapi_resource.bastion.name == "vnet-jumpbox-fixture-bastion" &&
      azapi_resource.bastion.parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture" &&
      azapi_resource.bastion.location == "northcentralus" &&
      length(azapi_resource.bastion.tags) == 0 &&
      azapi_resource.bastion.body.sku.name == "Standard" &&
      azapi_resource.bastion.body.properties.scaleUnits == 2 &&
      azapi_resource.bastion.body.properties.virtualNetwork == null &&
      length(azapi_resource.bastion.body.properties.ipConfigurations) == 1 &&
      azapi_resource.bastion.body.properties.ipConfigurations[0].name == "bastion-ipconfig" &&
      azapi_resource.bastion.body.properties.ipConfigurations[0].properties.privateIPAllocationMethod == "Dynamic" &&
      azapi_resource.bastion.body.properties.ipConfigurations[0].properties.subnet.id == azapi_resource.subnet.id &&
      azapi_resource.bastion.body.properties.ipConfigurations[0].properties.publicIPAddress.id == azapi_resource.public_ip.id &&
      tolist(azapi_resource.bastion.response_export_values) == tolist(["properties.dnsName", "properties.provisioningState", "sku.name"])
    )
    error_message = "Bastion host must be Standard SKU with 2 scale units, null virtualNetwork, and one IP configuration wired to AzureBastionSubnet and the Standard public IP."
  }

  assert {
    condition = (
      output.bastion_id == azapi_resource.bastion.id &&
      output.bastion_dns_name == "bst-fixture.bastion.azure.com" &&
      output.bastion_sku == "Standard"
    )
    error_message = "Bastion outputs must surface bastion_id, bastion_dns_name, and bastion_sku."
  }
}

run "custom_larger_subnet_and_tags_preserved" {
  command = plan

  variables {
    approve_bastion_public_ip = true
    subnet_address_prefix     = "10.43.2.0/24"
    tags = {
      environment = "dev"
      workload    = "foundry-agent-lab"
    }
  }

  assert {
    condition = (
      azapi_resource.subnet.body.properties.addressPrefix == "10.43.2.0/24" &&
      azapi_resource.public_ip.tags == tomap({ environment = "dev", workload = "foundry-agent-lab" }) &&
      azapi_resource.bastion.tags == tomap({ environment = "dev", workload = "foundry-agent-lab" })
    )
    error_message = "Custom /24 subnet ranges and caller tags must propagate to AzureBastionSubnet, the public IP, and the Bastion host."
  }
}

run "accept_uppercase_subscription_guid_and_larger_prefix" {
  command = plan

  variables {
    approve_bastion_public_ip = true
    subscription_id           = "AABBCCDD-1111-2222-3333-444455556666"
    subnet_address_prefix     = "10.0.0.0/16"
  }

  assert {
    condition = (
      azapi_resource.subnet.body.properties.addressPrefix == "10.0.0.0/16" &&
      azapi_resource.public_ip.parent_id == "/subscriptions/AABBCCDD-1111-2222-3333-444455556666/resourceGroups/rg-fixture" &&
      azapi_resource.bastion.parent_id == "/subscriptions/AABBCCDD-1111-2222-3333-444455556666/resourceGroups/rg-fixture"
    )
    error_message = "Uppercase subscription GUIDs and valid prefixes larger than /26 must be accepted."
  }
}

run "reject_subnet_smaller_than_26" {
  command = plan

  variables {
    approve_bastion_public_ip = true
    subnet_address_prefix     = "10.43.1.0/27"
  }

  expect_failures = [var.subnet_address_prefix]
}

run "reject_host_prefix_32" {
  command = plan

  variables {
    approve_bastion_public_ip = true
    subnet_address_prefix     = "10.43.1.1/32"
  }

  expect_failures = [var.subnet_address_prefix]
}

run "reject_invalid_subnet_cidr" {
  command = plan

  variables {
    approve_bastion_public_ip = true
    subnet_address_prefix     = "not-a-cidr"
  }

  expect_failures = [var.subnet_address_prefix]
}

run "reject_ipv6_subnet_cidr" {
  command = plan

  variables {
    approve_bastion_public_ip = true
    subnet_address_prefix     = "fd00::/64"
  }

  expect_failures = [var.subnet_address_prefix]
}

run "reject_invalid_subscription_id" {
  command = plan

  variables {
    approve_bastion_public_ip = true
    subscription_id           = "not-a-subscription-guid"
  }

  expect_failures = [var.subscription_id]
}
