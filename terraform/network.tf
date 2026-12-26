locals {
  private_dns_zone_names = {
    agentsvc           = "privatelink.agentsvc.azure-automation.net"
    ai_services        = "privatelink.services.ai.azure.com"
    cognitive_services = "privatelink.cognitiveservices.azure.com"
    cosmosdb           = "privatelink.documents.azure.com"
    key_vault          = "privatelink.vaultcore.azure.net"
    monitor            = "privatelink.monitor.azure.com"
    ods                = "privatelink.ods.opinsights.azure.com"
    oms                = "privatelink.oms.opinsights.azure.com"
    openai             = "privatelink.openai.azure.com"
    search             = "privatelink.search.windows.net"
    storage_blob       = "privatelink.blob.core.windows.net"
  }

  private_dns_zones = {
    for key, name in local.private_dns_zone_names : key => name
    if key != "storage_blob" || var.blob_private_dns_zone_id == null
  }
  blob_private_dns_zone_id = var.blob_private_dns_zone_id != null ? var.blob_private_dns_zone_id : azurerm_private_dns_zone.this["storage_blob"].id
  blob_private_dns_zone_resource_group = (
    var.blob_private_dns_zone_id != null ? split("/", var.blob_private_dns_zone_id)[4] : azurerm_resource_group.this.name
  )
}

resource "azurerm_virtual_network" "this" {
  address_space       = var.virtual_network_address_space
  location            = local.deployment_location
  name                = module.naming.virtual_network.name_unique
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

resource "azurerm_subnet" "private_endpoints" {
  address_prefixes = var.private_endpoint_subnet_address_prefixes
  name             = "snet-private-endpoints"
  # Network security group rules only apply to private endpoints when this is on.
  # Disabled stays the default so an existing subnet is unchanged.
  private_endpoint_network_policies = var.enable_private_endpoints_subnet_nsg ? "NetworkSecurityGroupEnabled" : "Disabled"
  resource_group_name               = azurerm_resource_group.this.name
  virtual_network_name              = azurerm_virtual_network.this.name
}

resource "azurerm_subnet" "agent_services" {
  address_prefixes     = var.agent_subnet_address_prefixes
  name                 = "snet-agent-services"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name

  delegation {
    name = "Microsoft.App.environments"

    service_delegation {
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
      name    = "Microsoft.App/environments"
    }
  }
}

resource "azurerm_private_dns_zone" "this" {
  for_each = local.private_dns_zones

  name                = each.value
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
  lifecycle { prevent_destroy = true }
}

resource "azurerm_private_dns_zone_virtual_network_link" "this" {
  for_each = local.private_dns_zone_names

  name                  = "link-${replace(each.key, "_", "-")}"
  private_dns_zone_name = each.key == "storage_blob" && var.blob_private_dns_zone_id != null ? each.value : azurerm_private_dns_zone.this[each.key].name
  resource_group_name   = each.key == "storage_blob" ? local.blob_private_dns_zone_resource_group : azurerm_resource_group.this.name
  virtual_network_id    = azurerm_virtual_network.this.id
  tags                  = local.tags
}

module "private_host_network" {
  source = "./modules/private-host-network"

  private_host_virtual_networks = var.private_host_virtual_networks
  resource_group_name           = azurerm_resource_group.this.name
  workload_virtual_network_id   = azurerm_virtual_network.this.id
  workload_virtual_network_name = azurerm_virtual_network.this.name
  # A bootstrap-owned blob zone is linked by bootstrap's peered_virtual_network_ids instead.
  private_dns_zone_names = { for key, zone in azurerm_private_dns_zone.this : key => zone.name }
  tags                   = local.tags
}

resource "azurerm_monitor_private_link_scope" "this" {
  ingestion_access_mode = "PrivateOnly"
  name                  = "ampls-${local.name_suffix}"
  query_access_mode     = "PrivateOnly"
  resource_group_name   = azurerm_resource_group.this.name
  tags                  = local.tags
}

resource "azurerm_monitor_private_link_scoped_service" "log_analytics" {
  linked_resource_id  = azapi_resource.platform_logs.id
  name                = "law-${local.name_suffix}"
  resource_group_name = azurerm_resource_group.this.name
  scope_name          = azurerm_monitor_private_link_scope.this.name
}

resource "azurerm_private_endpoint" "azure_monitor" {
  location            = local.deployment_location
  name                = "pe-monitor-${local.name_suffix}"
  resource_group_name = azurerm_resource_group.this.name
  subnet_id           = azurerm_subnet.private_endpoints.id
  tags                = local.tags

  private_dns_zone_group {
    name = "azure-monitor"
    private_dns_zone_ids = [
      azurerm_private_dns_zone.this["agentsvc"].id,
      azurerm_private_dns_zone.this["monitor"].id,
      azurerm_private_dns_zone.this["ods"].id,
      azurerm_private_dns_zone.this["oms"].id,
      local.blob_private_dns_zone_id,
    ]
  }

  private_service_connection {
    is_manual_connection           = false
    name                           = "azure-monitor"
    private_connection_resource_id = azurerm_monitor_private_link_scope.this.id
    subresource_names              = ["azuremonitor"]
  }
}