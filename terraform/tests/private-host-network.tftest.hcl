# Offline tests for private_host_virtual_networks (terraform/network.tf). Targets
# ./modules/private-host-network for the same mock_provider reason as
# subnet-nsgs.tftest.hcl.

mock_provider "azurerm" {}
mock_provider "azapi" {}

variables {
  resource_group_name           = "rg-aifnd-dev"
  workload_virtual_network_id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/virtualNetworks/vnet-aifnd-dev"
  workload_virtual_network_name = "vnet-aifnd-dev"
  private_dns_zone_names = {
    cosmosdb    = "privatelink.documents.azure.com"
    search      = "privatelink.search.windows.net"
    ai_services = "privatelink.services.ai.azure.com"
  }
}

run "default_creates_nothing" {
  command = plan

  module {
    source = "./modules/private-host-network"
  }

  assert {
    condition     = output.peering_count == 0 && output.dns_link_count == 0 && length(output.private_host_virtual_network_ids) == 0
    error_message = "With no private host VNets, nothing may be planned, so an existing deployment is unchanged."
  }
}

run "host_gets_two_way_peering_and_every_zone_link" {
  command = plan

  module {
    source = "./modules/private-host-network"
  }

  variables {
    private_host_virtual_networks = {
      host = { id = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-host/providers/Microsoft.Network/virtualNetworks/vnet-host" }
    }
  }

  assert {
    condition = (
      output.peering_count == 2 &&
      output.dns_link_count == 3 &&
      azurerm_virtual_network_peering.workload_to_host["host"].remote_virtual_network_id == var.private_host_virtual_networks.host.id &&
      azurerm_virtual_network_peering.workload_to_host["host"].allow_forwarded_traffic == false &&
      azapi_resource.host_to_workload["host"].parent_id == var.private_host_virtual_networks.host.id &&
      azapi_resource.host_to_workload["host"].body.properties.remoteVirtualNetwork.id == var.workload_virtual_network_id
    )
    error_message = "A host VNet must get peering in both directions and a link to every platform-owned zone."
  }

  assert {
    condition = (
      azurerm_private_dns_zone_virtual_network_link.host["host.ai_services"].name == "link-host-host-ai-services" &&
      azurerm_private_dns_zone_virtual_network_link.host["host.ai_services"].private_dns_zone_name == "privatelink.services.ai.azure.com" &&
      azurerm_private_dns_zone_virtual_network_link.host["host.ai_services"].registration_enabled == false &&
      azurerm_private_dns_zone_virtual_network_link.host["host.cosmosdb"].virtual_network_id == var.private_host_virtual_networks.host.id
    )
    error_message = "Zone links must target the host VNet, without auto-registration, and use stable names."
  }
}

run "existing_routing_skips_peering" {
  command = plan

  module {
    source = "./modules/private-host-network"
  }

  variables {
    private_host_virtual_networks = {
      hub = {
        id             = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-hub/providers/Microsoft.Network/virtualNetworks/vnet-hub"
        create_peering = false
      }
    }
  }

  assert {
    condition     = output.peering_count == 0 && output.dns_link_count == 3
    error_message = "create_peering = false must link the zones without creating any peering."
  }
}

run "rejects_a_non_vnet_id" {
  command = plan

  module {
    source = "./modules/private-host-network"
  }

  variables {
    private_host_virtual_networks = {
      host = { id = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-host/providers/Microsoft.Network/virtualNetworks/vnet-host/subnets/default" }
    }
  }

  expect_failures = [var.private_host_virtual_networks]
}

run "rejects_an_unsafe_key" {
  command = plan

  module {
    source = "./modules/private-host-network"
  }

  variables {
    private_host_virtual_networks = {
      "My_Host" = { id = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-host/providers/Microsoft.Network/virtualNetworks/vnet-host" }
    }
  }

  expect_failures = [var.private_host_virtual_networks]
}
