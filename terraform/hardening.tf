# Opt-in hardening. Every control is off by default so an existing deployment
# plans no changes. scripts/prepare-fresh-install.ps1 writes the recommended
# values for new installs. See terraform/README.md, "Hardening options".

module "subnet_nsgs" {
  source = "./modules/subnet-nsgs"

  name_suffix         = local.name_suffix
  resource_group_name = azurerm_resource_group.this.name
  location            = local.deployment_location
  tags                = local.tags

  enable_private_endpoints_nsg = var.enable_private_endpoints_subnet_nsg
  private_endpoints_subnet_id  = azurerm_subnet.private_endpoints.id

  enable_agent_services_nsg = var.enable_agent_services_subnet_nsg
  agent_services_subnet_id  = azurerm_subnet.agent_services.id

  enable_jumpbox_nsg                    = var.enable_jumpbox_subnet_nsg && local.management_network_enabled
  jumpbox_location                      = var.jumpbox_location
  jumpbox_subnet_id                     = try(azurerm_subnet.jumpbox[0].id, null)
  jumpbox_subnet_address_prefixes       = var.jumpbox_subnet_address_prefixes
  jumpbox_virtual_network_address_space = var.jumpbox_virtual_network_address_space
}

module "platform_alerts" {
  source = "./modules/platform-alerts"

  enabled             = var.enable_platform_alerts
  name_suffix         = local.name_suffix
  resource_group_name = azurerm_resource_group.this.name
  resource_group_id   = azurerm_resource_group.this.id
  foundry_account_id  = module.ai_foundry.resource_id
  alert_email_address = var.alert_email_address
  tags                = local.tags

  model_latency_threshold_ms = var.model_latency_alert_threshold_ms
  model_throttling_threshold = var.model_throttling_alert_threshold
  monthly_budget             = var.platform_monthly_budget
}
