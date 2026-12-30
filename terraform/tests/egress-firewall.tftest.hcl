# Offline tests for the optional egress firewall consumed by terraform/egress-firewall.tf.
# Targeting ./modules/egress-firewall lets native `terraform -chdir=terraform test` run
# despite the `mock_provider` limitation with ephemeral resources in the root module.

mock_provider "azurerm" {
  mock_resource "azurerm_firewall" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/azureFirewalls/afw-aifnd-dev"
    }
  }
  mock_resource "azurerm_firewall_policy" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/firewallPolicies/afwp-aifnd-dev"
    }
  }
  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/virtualNetworks/vnet-aifnd-dev/subnets/AzureFirewallSubnet"
    }
  }
  mock_resource "azurerm_public_ip" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/publicIPAddresses/pip-afw-aifnd-dev"
    }
  }
  mock_resource "azurerm_route_table" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/routeTables/rt-egress-aifnd-dev"
    }
  }
}

variables {
  name_suffix          = "aifnd-dev"
  resource_group_name  = "rg-aifnd-dev"
  location             = "westus3"
  virtual_network_name = "vnet-aifnd-dev"
  routed_subnet_ids = {
    agent_services = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/virtualNetworks/vnet-aifnd-dev/subnets/snet-agent-services"
  }
}

run "default_creates_nothing" {
  command = plan

  module {
    source = "./modules/egress-firewall"
  }

  assert {
    condition = (
      length(azurerm_firewall.this) == 0 &&
      length(azurerm_route_table.egress) == 0 &&
      length(azurerm_subnet_route_table_association.egress) == 0 &&
      output.public_ip_count == 0 &&
      output.route_table_id == null
    )
    error_message = "mode = none must plan no firewall, public IP, route table or association, so an existing deployment is unchanged."
  }
}

run "create_needs_public_ip_approval" {
  command = plan

  module {
    source = "./modules/egress-firewall"
  }

  variables {
    mode = "create"
  }

  expect_failures = [var.approve_public_ip]
}

run "existing_needs_private_ip" {
  command = plan

  module {
    source = "./modules/egress-firewall"
  }

  variables {
    mode = "existing"
  }

  expect_failures = [var.existing_firewall_private_ip]
}

run "create_standard_by_default" {
  command = apply

  module {
    source = "./modules/egress-firewall"
  }

  variables {
    mode                       = "create"
    approve_public_ip          = true
    allowed_fqdns              = ["api.contoso.com"]
    log_analytics_workspace_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.OperationalInsights/workspaces/log-aifnd-dev"
  }

  assert {
    condition = (
      azurerm_firewall.this[0].sku_tier == "Standard" &&
      azurerm_firewall_policy.this[0].sku == "Standard" &&
      azurerm_firewall_policy.this[0].threat_intelligence_mode == "Deny" &&
      azurerm_firewall_policy.this[0].dns[0].proxy_enabled &&
      length(azurerm_subnet.firewall_management) == 0 &&
      length(azurerm_firewall.this[0].management_ip_configuration) == 0 &&
      output.public_ip_count == 1
    )
    error_message = "create must default to a Standard firewall and policy with DNS proxy, threat intelligence set to deny, one public IP and no management subnet."
  }

  assert {
    condition = (
      one(azurerm_route_table.egress[0].route).address_prefix == "0.0.0.0/0" &&
      one(azurerm_route_table.egress[0].route).next_hop_in_ip_address == azurerm_firewall.this[0].ip_configuration[0].private_ip_address &&
      length(azurerm_route_table.egress[0].route) == 1 &&
      length(azurerm_subnet_route_table_association.egress) == 1
    )
    error_message = "Only the default route may go to the firewall, so private endpoint and peering traffic stays direct."
  }

  assert {
    condition = (
      azurerm_monitor_diagnostic_setting.firewall[0].log_analytics_destination_type == "Dedicated" &&
      contains(output.required_fqdns, "login.microsoftonline.com") &&
      contains(output.required_fqdns, "mcr.microsoft.com") &&
      contains(output.required_fqdns, "api.contoso.com") &&
      length(azurerm_firewall_policy_rule_collection_group.this[0].application_rule_collection) == 2
    )
    error_message = "Logs must use resource-specific tables, and the allow list must hold the platform names plus the customer's extra names."
  }
}

run "basic_adds_management_subnet_and_alert_only_policy" {
  command = apply

  module {
    source = "./modules/egress-firewall"
  }

  variables {
    mode              = "create"
    sku_tier          = "Basic"
    approve_public_ip = true
  }

  override_resource {
    target = azurerm_subnet.firewall_management
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-aifnd-dev/providers/Microsoft.Network/virtualNetworks/vnet-aifnd-dev/subnets/AzureFirewallManagementSubnet"
    }
  }

  assert {
    condition = (
      azurerm_firewall.this[0].sku_tier == "Basic" &&
      azurerm_firewall_policy.this[0].sku == "Basic" &&
      azurerm_firewall_policy.this[0].name == "afwp-aifnd-dev-basic" &&
      azurerm_firewall_policy.this[0].threat_intelligence_mode == "Alert" &&
      length(azurerm_firewall_policy.this[0].dns) == 0 &&
      azurerm_subnet.firewall_management[0].name == "AzureFirewallManagementSubnet" &&
      length(azurerm_firewall.this[0].management_ip_configuration) == 1 &&
      output.public_ip_count == 2 &&
      length(azurerm_firewall_policy_rule_collection_group.this[0].application_rule_collection) == 1
    )
    error_message = "Basic needs a Basic policy without DNS proxy, alert-only threat intelligence, a management subnet and a second public IP."
  }
}

run "existing_only_routes" {
  command = apply

  module {
    source = "./modules/egress-firewall"
  }

  variables {
    mode                         = "existing"
    existing_firewall_private_ip = "10.0.0.4"
  }

  assert {
    condition = (
      length(azurerm_firewall.this) == 0 &&
      output.public_ip_count == 0 &&
      one(azurerm_route_table.egress[0].route).next_hop_in_ip_address == "10.0.0.4" &&
      length(azurerm_subnet_route_table_association.egress) == 1
    )
    error_message = "mode = existing must only add the route table pointing at the given firewall."
  }
}

run "rejects_small_firewall_subnet_and_bad_fqdn" {
  command = plan

  module {
    source = "./modules/egress-firewall"
  }

  variables {
    firewall_subnet_address_prefixes = ["10.42.3.0/27"]
    allowed_fqdns                    = ["https://api.contoso.com/path"]
  }

  expect_failures = [var.firewall_subnet_address_prefixes, var.allowed_fqdns]
}
