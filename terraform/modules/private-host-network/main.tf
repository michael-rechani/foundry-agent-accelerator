# Connects existing private hosts (Path A in docs/zero-to-first-reply.md) to the
# platform: optional two-way peering with the workload VNet, plus a link from
# every platform-owned private DNS zone. Nothing here is public.

variable "private_host_virtual_networks" {
  type = map(object({
    id             = string
    create_peering = optional(bool, true)
  }))
  description = "Existing private host VNets (short name => settings) to connect to the platform."
  default     = {}
  nullable    = false

  validation {
    condition     = alltrue([for key in keys(var.private_host_virtual_networks) : can(regex("^[a-z0-9][a-z0-9-]{0,29}$", key))])
    error_message = "Each private_host_virtual_networks key must be 1 to 30 lowercase letters, digits or hyphens, starting with a letter or digit."
  }

  validation {
    condition = alltrue([
      for network in values(var.private_host_virtual_networks) :
      can(regex("(?i)^/subscriptions/[0-9a-f-]{36}/resourceGroups/[^/]+/providers/Microsoft\\.Network/virtualNetworks/[^/]+$", network.id))
    ])
    error_message = "Each private_host_virtual_networks id must be a virtual network resource ID (/subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.Network/virtualNetworks/<name>)."
  }
}

variable "resource_group_name" {
  type        = string
  description = "Resource group that holds the workload VNet and the private DNS zones."
}

variable "workload_virtual_network_id" {
  type        = string
  description = "Resource ID of the platform workload VNet."
}

variable "workload_virtual_network_name" {
  type        = string
  description = "Name of the platform workload VNet."
}

variable "private_dns_zone_names" {
  type        = map(string)
  description = "Platform-owned private DNS zones (key => zone name) to link to each host VNet."
}

variable "tags" {
  type        = map(string)
  description = "Tags applied to the DNS zone links."
  default     = {}
}

locals {
  peered_networks = {
    for key, network in var.private_host_virtual_networks : key => network.id
    if network.create_peering
  }

  dns_links = merge([
    for host, network in var.private_host_virtual_networks : {
      for zone, zone_name in var.private_dns_zone_names : "${host}.${zone}" => {
        host               = host
        zone               = zone
        zone_name          = zone_name
        virtual_network_id = network.id
      }
    }
  ]...)
}

resource "azurerm_virtual_network_peering" "workload_to_host" {
  for_each = local.peered_networks

  allow_forwarded_traffic   = false
  allow_gateway_transit     = false
  name                      = "peer-workload-to-host-${each.key}"
  remote_virtual_network_id = each.value
  resource_group_name       = var.resource_group_name
  use_remote_gateways       = false
  virtual_network_name      = var.workload_virtual_network_name
}

# azapi so the host VNet can sit in another resource group or subscription.
resource "azapi_resource" "host_to_workload" {
  for_each = local.peered_networks

  type      = "Microsoft.Network/virtualNetworks/virtualNetworkPeerings@2024-05-01"
  name      = "peer-to-${var.workload_virtual_network_name}"
  parent_id = each.value
  body = {
    properties = {
      remoteVirtualNetwork      = { id = var.workload_virtual_network_id }
      allowVirtualNetworkAccess = true
      allowForwardedTraffic     = false
      allowGatewayTransit       = false
      useRemoteGateways         = false
    }
  }
}

resource "azurerm_private_dns_zone_virtual_network_link" "host" {
  for_each = local.dns_links

  name                  = "link-host-${each.value.host}-${replace(each.value.zone, "_", "-")}"
  private_dns_zone_name = each.value.zone_name
  registration_enabled  = false
  resource_group_name   = var.resource_group_name
  virtual_network_id    = each.value.virtual_network_id
  tags                  = var.tags
}

output "private_host_virtual_network_ids" {
  description = "Connected private host VNets (short name => resource ID)."
  value       = { for key, network in var.private_host_virtual_networks : key => network.id }
}

output "peering_count" {
  description = "Planned peerings, counting both directions."
  value       = length(azurerm_virtual_network_peering.workload_to_host) + length(azapi_resource.host_to_workload)
}

output "dns_link_count" {
  description = "Planned private DNS zone links to host VNets."
  value       = length(azurerm_private_dns_zone_virtual_network_link.host)
}
