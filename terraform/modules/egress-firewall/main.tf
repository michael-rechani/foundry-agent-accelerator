# Optional Azure Firewall for outbound traffic from the Lab and agent subnets.
# See docs/agent-security.md for what it covers, what it doesn't, and the cost.

locals {
  create   = var.mode == "create"
  route    = var.mode != "none"
  is_basic = var.sku_tier == "Basic"

  # Deny is the firewall default: anything not allowed below is dropped and logged.
  platform_fqdns = {
    # Container Apps and Foundry Agent Service pull platform images and binaries here.
    container-platform = [
      "mcr.microsoft.com",
      "*.data.mcr.microsoft.com",
      "packages.aks.azure.com",
      "acs-mirror.azureedge.net",
    ]
    # Microsoft Entra ID sign-in and managed identity tokens, including the regional
    # control-<region>.identity.azure.net and <region>.login.microsoft.com hosts that
    # Foundry Agent Service needs.
    entra-and-managed-identity = [
      "login.microsoftonline.com",
      "*.login.microsoftonline.com",
      "login.microsoft.com",
      "*.login.microsoft.com",
      "*.identity.azure.net",
    ]
    azure-resource-manager = [
      "management.azure.com",
    ]
    # Monitoring ingestion. With Azure Monitor Private Link these names resolve to private
    # endpoints and never reach the firewall; the rule covers setups without it.
    azure-monitor = [
      "*.ods.opinsights.azure.com",
      "*.oms.opinsights.azure.com",
      "*.monitoring.azure.com",
      "*.in.applicationinsights.azure.com",
      "*.handler.control.monitor.azure.com",
      "*.ingest.monitor.azure.com",
      "settings.sdk.monitor.azure.com",
    ]
    # Container Apps platform telemetry and extension endpoints, seen denied in the dev Lab
    # when they were missing.
    container-apps-platform = [
      "gcs.prod.monitoring.core.windows.net",
      "*.prod.warm.ingest.monitor.core.windows.net",
      "*.ext.azurecontainerapps.dev",
    ]
  }

  next_hop_ip = local.create ? azurerm_firewall.this[0].ip_configuration[0].private_ip_address : var.existing_firewall_private_ip
}

resource "azurerm_subnet" "firewall" {
  count = local.create ? 1 : 0

  name                 = "AzureFirewallSubnet"
  address_prefixes     = var.firewall_subnet_address_prefixes
  resource_group_name  = var.resource_group_name
  virtual_network_name = var.virtual_network_name

  lifecycle {
    precondition {
      condition     = var.virtual_network_name != null
      error_message = "mode = create needs virtual_network_name."
    }
  }
}

resource "azurerm_subnet" "firewall_management" {
  count = local.create && local.is_basic ? 1 : 0

  name                 = "AzureFirewallManagementSubnet"
  address_prefixes     = var.management_subnet_address_prefixes
  resource_group_name  = var.resource_group_name
  virtual_network_name = var.virtual_network_name
}

resource "azurerm_public_ip" "firewall" {
  count = local.create ? 1 : 0

  name                = "pip-afw-${var.name_suffix}"
  allocation_method   = "Static"
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = "Standard"
  tags                = var.tags

  # Azure Firewall tags its public IPs (FirstPartyUsage); without this every apply replaces them.
  lifecycle {
    ignore_changes = [ip_tags]
  }
}

resource "azurerm_public_ip" "firewall_management" {
  count = local.create && local.is_basic ? 1 : 0

  name                = "pip-afw-mgmt-${var.name_suffix}"
  allocation_method   = "Static"
  location            = var.location
  resource_group_name = var.resource_group_name
  sku                 = "Standard"
  tags                = var.tags

  # Azure Firewall tags its public IPs (FirstPartyUsage); without this every apply replaces them.
  lifecycle {
    ignore_changes = [ip_tags]
  }
}

# The policy tier must match the firewall tier, and Azure can't change a policy's tier,
# so the tier is part of the name and a tier change creates the new policy first.
resource "azurerm_firewall_policy" "this" {
  count = local.create ? 1 : 0

  name                     = "afwp-${var.name_suffix}-${lower(var.sku_tier)}"
  location                 = var.location
  resource_group_name      = var.resource_group_name
  sku                      = var.sku_tier
  threat_intelligence_mode = local.is_basic ? "Alert" : "Deny"
  tags                     = var.tags

  # Basic has no DNS proxy.
  dynamic "dns" {
    for_each = local.is_basic ? [] : [1]
    content {
      proxy_enabled = true
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "azurerm_firewall_policy_rule_collection_group" "this" {
  count = local.create ? 1 : 0

  name               = "egress"
  firewall_policy_id = azurerm_firewall_policy.this[0].id
  priority           = 200

  application_rule_collection {
    name     = "platform-required"
    priority = 200
    action   = "Allow"

    dynamic "rule" {
      for_each = local.platform_fqdns
      content {
        name              = rule.key
        source_addresses  = var.source_address_prefixes
        destination_fqdns = rule.value

        protocols {
          type = "Https"
          port = 443
        }
      }
    }
  }

  dynamic "application_rule_collection" {
    for_each = length(var.allowed_fqdns) > 0 ? [1] : []
    content {
      name     = "customer-allowed"
      priority = 300
      action   = "Allow"

      rule {
        name              = "customer-allowed"
        source_addresses  = var.source_address_prefixes
        destination_fqdns = var.allowed_fqdns

        protocols {
          type = "Https"
          port = 443
        }
      }
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

# Standard and Premium switch tiers in place. Moving to or from Basic adds or removes the
# management IP configuration, which rebuilds the firewall; the data public IP is kept.
resource "azurerm_firewall" "this" {
  count = local.create ? 1 : 0

  name                = "afw-${var.name_suffix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  sku_name            = "AZFW_VNet"
  sku_tier            = var.sku_tier
  firewall_policy_id  = azurerm_firewall_policy.this[0].id
  tags                = var.tags

  ip_configuration {
    name                 = "egress"
    subnet_id            = azurerm_subnet.firewall[0].id
    public_ip_address_id = azurerm_public_ip.firewall[0].id
  }

  dynamic "management_ip_configuration" {
    for_each = local.is_basic ? [1] : []
    content {
      name                 = "management"
      subnet_id            = azurerm_subnet.firewall_management[0].id
      public_ip_address_id = azurerm_public_ip.firewall_management[0].id
    }
  }

  depends_on = [azurerm_firewall_policy_rule_collection_group.this]
}

resource "azurerm_monitor_diagnostic_setting" "firewall" {
  count = local.create ? 1 : 0

  name                           = "firewall-to-log-analytics"
  target_resource_id             = azurerm_firewall.this[0].id
  log_analytics_workspace_id     = var.log_analytics_workspace_id
  log_analytics_destination_type = "Dedicated"

  enabled_log {
    category_group = "allLogs"
  }
}

resource "azurerm_route_table" "egress" {
  count = local.route ? 1 : 0

  name                = "rt-egress-${var.name_suffix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  # Only the default route changes. Virtual network, peering and private endpoint
  # system routes are more specific, so that traffic stays direct.
  route {
    name                   = "internet-through-firewall"
    address_prefix         = "0.0.0.0/0"
    next_hop_type          = "VirtualAppliance"
    next_hop_in_ip_address = local.next_hop_ip
  }
}

resource "azurerm_subnet_route_table_association" "egress" {
  for_each = local.route ? var.routed_subnet_ids : {}

  subnet_id      = each.value
  route_table_id = azurerm_route_table.egress[0].id
}
