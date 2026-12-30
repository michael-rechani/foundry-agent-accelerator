# Optional outbound (egress) control. Off by default so small deployments stay cheap.
# See docs/agent-security.md.

module "egress_firewall" {
  source = "./modules/egress-firewall"

  mode                = var.egress_firewall_mode
  sku_tier            = var.egress_firewall_sku_tier
  approve_public_ip   = var.approve_egress_firewall_public_ip
  name_suffix         = local.name_suffix
  resource_group_name = azurerm_resource_group.this.name
  location            = local.deployment_location
  tags                = local.tags

  virtual_network_name               = azurerm_virtual_network.this.name
  firewall_subnet_address_prefixes   = var.egress_firewall_subnet_address_prefixes
  management_subnet_address_prefixes = var.egress_firewall_management_subnet_address_prefixes
  existing_firewall_private_ip       = var.egress_firewall_private_ip
  source_address_prefixes            = var.virtual_network_address_space
  allowed_fqdns                      = var.egress_firewall_allowed_fqdns
  log_analytics_workspace_id         = azapi_resource.platform_logs.id

  # The Lab subnet lives in workbench/infra and attaches the egress_route_table_id output.
  routed_subnet_ids = {
    agent_services = azurerm_subnet.agent_services.id
  }
}
